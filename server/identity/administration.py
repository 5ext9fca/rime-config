import secrets

from server.identity.authentication import digest
from server.shared import component
from server.storage.database import transaction


def manage(path, user, action, device):
    with transaction(path, write=action != "list") as db:
        if action == "rotate":
            token = secrets.token_urlsafe(48)
            h = digest(token)
            db.execute("INSERT INTO reserved_tokens VALUES (?)", (h,))
            db.execute("INSERT OR REPLACE INTO enrollment VALUES (?,?)", (user, h))
            return [token]
        elif action == "list":
            return [
                name + (" active" if active else " revoked")
                for name, active in db.execute(
                    "SELECT device,current!='' FROM credentials WHERE user=?", (user,)
                )
            ]
        else:
            key = (user, component(device or ""))
            sql = (
                "UPDATE credentials SET seed='',current='',previous='',previous_until=0 WHERE user=? AND device=?"
                if action == "revoke"
                else "DELETE FROM credentials WHERE user=? AND device=? AND current=''"
            )
            if not db.execute(sql, key).rowcount:
                raise ValueError("Unknown device or not revoked")
    return []
