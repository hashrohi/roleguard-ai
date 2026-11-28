"""Thin XML-RPC client for Odoo. One Session = one logged-in user."""
import xmlrpc.client


class LoginFailed(Exception):
    pass


class Session:
    def __init__(self, url: str, db: str, login: str, password: str):
        self.url, self.db, self.login, self.password = url.rstrip("/"), db, login, password
        common = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/common", allow_none=True)
        self.uid = common.authenticate(db, login, password, {})
        if not self.uid:
            raise LoginFailed(login)
        self._models = xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/object", allow_none=True)
        self._has_access = None  # None = not known yet; False = Odoo older than 18

    def call(self, model: str, method: str, *args, **kwargs):
        """Run model.method(*args, **kwargs) as this user. Odoo errors raise xmlrpc Fault."""
        return self._models.execute_kw(
            self.db, self.uid, self.password, model, method, list(args), kwargs
        )

    def try_call(self, model: str, method: str, *args, **kwargs):
        """Like call(), but returns (ok, result_or_error_text) instead of raising."""
        try:
            return True, self.call(model, method, *args, **kwargs)
        except xmlrpc.client.Fault as fault:
            return False, _short(fault.faultString)


    def can(self, model: str, ids: list, op: str) -> bool:
        """May this user do `op` on these records (or, with no ids, on the model at all)?"""
        if self._has_access is not False:
            ok, result = self.try_call(model, "has_access", ids, operation=op)
            if ok:
                self._has_access = True
                return bool(result)
            if self._has_access or "has_access" not in result:
                return False
            self._has_access = False  # the method does not exist: Odoo 17 or older
        if not ids:
            ok, result = self.try_call(model, "check_access_rights", op, raise_exception=False)
            return bool(ok and result)
        ok, result = self.try_call(model, "check_access_rule", ids, op)
        # Older servers cannot send back the "None" this method returns; that still means allowed.
        return ok or "cannot marshal None" in result


def _short(text: str) -> str:
    """Odoo sends a full traceback; keep only the last meaningful line."""
    lines = [line.strip() for line in str(text).strip().splitlines() if line.strip()]
    return lines[-1][:300] if lines else "error"


def admin_session(env: dict) -> Session:
    return Session(env["ODOO_URL"], env["ODOO_DB"], env["ODOO_ADMIN_LOGIN"], env["ODOO_ADMIN_PASSWORD"])


def target_admin(target: dict) -> Session:
    return Session(target["url"], target["db"], target["admin_login"], target["admin_password"])
