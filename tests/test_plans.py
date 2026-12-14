import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from client.application.execution import execute_workflow
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import client.core.plans as plans
import client.cli as cli
import client.application.runtime as runtime
from client.native.schedule import DEFAULT_SCHEDULE
from client.platforms.platform_execution import get_executor, WindowsExecutor, UnixExecutor


class PlanTests(unittest.TestCase):
    def workflow(self, platform='windows'):
        return plans.workflow(platform, remote=True, configuration=True, dictionaries=True,
                              store=False, third_party=True, native_backend='weasel')

    def test_cross_platform_configuration_and_native_decisions_match(self):
        expected = None
        for platform in ('windows','linux','macos'):
            self.assertEqual(self.workflow(platform)['version'],7)
            native=plans.maintenance(platform,DEFAULT_SCHEDULE,{'last_attempt':10000,'last_success':10000},'x',10001)
            if expected is None:expected=native['steps']
            self.assertEqual(native['steps'],expected)


    def test_preview_and_live_plan_share_stage_decisions(self):
        from client.application.planning import plan_cycle
        from client.application.context import CycleContext
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ctx = CycleContext(target=root, state=root/"state", device_config_path=root/"identity",
                device_id="one", sync_dir=root/"sync", store=None,
                scope={"configuration":{"enabled":True,"files":["custom_phrase.txt"]},
                       "dictionaries":{"enabled":False,"names":[]}},
                automation={"deployment":{"enabled":True}}, third_party={"enabled":False,"source":{"files":[]}},
                remote={"enabled":True,"token":"fixture-secret"}, native=None, backend="snapshots-only",
                dry_run=True, resources_only=False, check=False, adopt=False)
            def decisions(plan):
                return [{k:v for k,v in step.items() if k != "details"} for step in plan["steps"]]
            self.assertEqual(decisions(plan_cycle(ctx, True)), decisions(plan_cycle(ctx)))
            self.assertNotIn("fixture-secret", repr(ctx))
            self.assertFalse(ctx.state.exists())

    def test_unknown_contracts_rejected_before_dispatch(self):
        handlers={k:Mock(return_value={'status':'success','reason':'test'}) for k in plans.STAGES_V7}
        cases=[]
        for field,value in [('version',2),('version',True),('kind','unknown'),('platform','unknown'),('platform','wsl')]:
            plan=self.workflow();plan[field]=value;cases.append(plan)
        plan=self.workflow();plan['steps'][0]['action']='shell';cases.append(plan)
        plan=self.workflow();plan['steps'][0]['requires']=['phrase-apply'];cases.append(plan)
        plan=self.workflow();plan['steps'][0]['extra']='bad';cases.append(plan)
        for plan in cases:
            with self.assertRaises(ValueError):execute_workflow(plan,handlers)
        for handler in handlers.values():handler.assert_not_called()

    def test_dependency_failure_does_not_block_independent_refresh(self):
        handlers={k:Mock(return_value={'status':'success','reason':'test'}) for k in plans.STAGES_V7}
        handlers['remote-sync'].return_value={'status':'failed','reason':'network'}
        result=execute_workflow(self.workflow(),handlers)
        handlers['third-party-refresh'].assert_called_once()
        self.assertEqual(result['steps'][1]['status'],'skipped')

    def test_invalid_outcome_records_aborted_run(self):
        reports = []
        handlers = {key: lambda: {} for key in plans.STAGES_V7}
        with self.assertRaises(ValueError):
            execute_workflow(self.workflow(), handlers, lambda r: reports.append(copy.deepcopy(r)))
        self.assertEqual(reports[-1]['steps'][0]['status'], 'failed')
        self.assertEqual(reports[-1]['steps'][1]['status'], 'blocked')

    def test_report_marks_aborted_run_instead_of_old_success(self):
        published=[]
        handlers={k:Mock(return_value={'status':'success','reason':'test'}) for k in plans.STAGES_V7}
        handlers['third-party-refresh'].side_effect=OSError('simulated')
        with self.assertRaises(OSError):execute_workflow(self.workflow(),handlers,publish=lambda r:published.append(copy.deepcopy(r)))
        self.assertEqual(published[0]['steps'][0]['status'],'pending')
        self.assertEqual(published[-1]['steps'][2]['status'],'failed')
        self.assertEqual(published[-1]['steps'][-1]['status'],'blocked')

    def test_platform_dispatch_is_explicit_and_preserves_service_arguments(self):
        with self.assertRaises(ValueError):get_executor('wsl')
        self.assertIsInstance(get_executor('windows'),WindowsExecutor)
        for name in ('linux','macos'):
            self.assertIsInstance(get_executor(name),UnixExecutor)
        with patch('client.platforms.windows.windows_service.manage_windows',return_value=0) as win:
            get_executor('windows').service('status',None,None)
            win.assert_called_once_with('status',None,None,None)
        with patch('client.services.unix_service.manage_unix',return_value=0) as unix:
            get_executor('macos').service('status',None,None)
            unix.assert_called_once_with('status',None,None,None,'Darwin')
        self.assertEqual(get_executor('linux').observe_idle(30,delegated=True).state,'delegated')

    def test_plan_json_no_network_no_state_writes_and_no_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);target=root/'Rime';target.mkdir()
            identity=root/'device.local.json'
            token='secret-test-only-'+'x'*40
            identity.write_text(json.dumps({'version':1,'installation_id':'test','token':token,'target':str(target)}))
            remote=root/'remote.json'
            remote.write_text(json.dumps({'enabled':True,'url':'https://invalid.test/rime/v1/state','interval_seconds':60,'retry_seconds':30,'auto_expand_dictionaries':False,'token_refresh_seconds':0,'timeout_seconds':1}))
            manifest=root/'manifest.json'
            manifest.write_text(json.dumps({'version':1,'configuration':{'enabled':True,'files':['custom_phrase.txt']},
                                            'dictionaries':{'enabled':True,'names':['old']}}))
            (target/'new.userdb').mkdir()
            cmd=[sys.executable,'-m','client','plan','--json','--config-dir',str(root/'profile'),'--target',str(target),
                 '--device-config',str(identity),'--remote-config',str(remote),'--sync-config',str(manifest),
                 '--paths-state',str(root/'paths.local.json'),'--state-dir',str(root/'state'),
                 '--native-sync-all-command',json.dumps([sys.executable,'-c','raise SystemExit(99)'])]
            before={str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}
            result=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',timeout=15)
            self.assertEqual(result.returncode,0,result.stderr)
            plan=json.loads(result.stdout);plans.validate(plan)
            self.assertEqual(plan['kind'],'workflow-plan')
            self.assertEqual(plan['steps'][0]['details']['native_preview']['steps'][0]['action'],'observe')
            self.assertEqual(plan['steps'][0]['details']['phrase']['path'],str(target/'custom_phrase.txt'))
            self.assertNotIn(token,result.stdout)
            self.assertNotIn('SystemExit',result.stdout)
            self.assertFalse((root/'state').exists())
            after={str(p.relative_to(root)):p.read_bytes() for p in root.rglob('*') if p.is_file()}
            self.assertEqual(after,before)


if __name__=='__main__':unittest.main()
