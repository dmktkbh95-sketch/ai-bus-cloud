"""Trusted local host adapter for one already-authorized Calculator dispatch.

No listener, dynamic app target, grant creation, command/shell execution or
automatic retry. Callbacks are trusted local platform functions, never model
or external inputs. Production glue must independently verify account,
installed platform adapter and current OS authorization.
"""
from local_focus_dispatch import LocalFocusDispatch, DISPATCH_ID

BUNDLE = 'com.apple.calculator'


def _report(state):
    return {'state': state, 'effect_verified': False}


def _permissions(accessibility, stopped):
    try:
        allowed = accessibility() is True
        running = stopped() is False
        return allowed, not running
    except Exception:
        return False, True


def run_exact_calculator(dispatch, owner, device, dispatch_id, *,
                         accessibility, stopped, focus_calculator):
    """Claim/confirm only this exact dispatch; report backend outcome, not proof.

    The receiver calls a fixed no-argument Calculator callback. The platform
    must perform a final local permission/stop check at invocation. A crash or
    exception after confirmation is never retried. SQLite and physical UI are
    not a single transaction; independently verify the actual visible effect.
    """
    if (not isinstance(dispatch, LocalFocusDispatch) or type(dispatch_id) is not str
            or not DISPATCH_ID.fullmatch(dispatch_id)
            or not all(callable(fn) for fn in (accessibility, stopped, focus_calculator))):
        return _report('not_claimed')
    allowed, stop = _permissions(accessibility, stopped)
    if not allowed or stop:
        return _report('blocked')
    claim = dispatch.claim_exact(owner, device, dispatch_id, accessibility=allowed, stopped=stop)
    if claim != {'dispatch_id': dispatch_id, 'bundle_id': BUNDLE}:
        return _report('not_claimed')
    allowed, stop = _permissions(accessibility, stopped)
    if not dispatch.confirm_claim(owner, device, dispatch_id, accessibility=allowed, stopped=stop):
        return _report('blocked')
    # Confirmation is irreversible; if anything is uncertain from here on,
    # consume the outcome as unknown without another effect or retry.
    outcome = 'outcome_unknown'
    try:
        allowed, stop = _permissions(accessibility, stopped)
        if allowed and not stop and dispatch.devices.is_bound(owner, device):
            if focus_calculator() is True:
                outcome = 'provider_reported_success'
    except Exception:
        pass
    if not dispatch.finish(owner, device, dispatch_id, outcome):
        return _report('outcome_unknown')
    return _report(outcome)
