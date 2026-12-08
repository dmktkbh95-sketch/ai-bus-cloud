"""HARU experimental capability router. No server integration or execution authority.
Trusted host creates grants and adapters. Untrusted model supplies proposal JSON only.
"""
from dataclasses import dataclass
import hashlib
import json
import re
from types import MappingProxyType

MAX_REQUEST = 8192
MAX_RESULT = 16384
NAME = re.compile(r'[a-z][a-z0-9_]{0,63}\Z')
RESOURCE = re.compile(r'[a-zA-Z0-9_-]{1,80}\Z')


def canonical(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(',', ':')).encode('utf-8')


def unique_object(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError('duplicate_key')
        result[k] = v
    return result


def bad_constant(_):
    raise ValueError('nonfinite_json')


@dataclass(frozen=True)
class Grant:
    actor: str
    conversation: str
    resources: frozenset
    capabilities: frozenset


@dataclass(frozen=True)
class Capability:
    name: str
    mode: str  # read or proposal; proposal never has handler
    adapter: str
    handler: object = None


class Router:
    def __init__(self, capabilities=()):
        registry = {}
        for cap in capabilities:
            if (not isinstance(cap, Capability) or not NAME.fullmatch(cap.name)
                    or cap.name in registry or cap.mode not in ('read', 'proposal')
                    or (cap.mode == 'read' and not callable(cap.handler))
                    or (cap.mode == 'proposal' and cap.handler is not None)):
                raise ValueError('invalid_capability')
            registry[cap.name] = cap
        self.registry = MappingProxyType(registry)

    def catalog(self, grant):
        return [{'tool': cap.name, 'mode': cap.mode, 'adapter': cap.adapter}
                for cap in self.registry.values() if cap.name in grant.capabilities]

    def route(self, raw, grant):
        def denied(code):
            return {'status': 'blocked', 'code': code, 'executed': False}
        if not isinstance(grant, Grant) or not grant.actor or not grant.conversation:
            return denied('missing_trusted_context')
        try:
            if not isinstance(raw, str) or len(raw.encode('utf-8')) > MAX_REQUEST:
                return denied('invalid_size')
            p = json.loads(raw, object_pairs_hook=unique_object, parse_constant=bad_constant)
            if type(p) is not dict or set(p) != {'tool', 'arguments'}:
                return denied('invalid_proposal')
            name, args = p['tool'], p['arguments']
            if not isinstance(name, str) or not NAME.fullmatch(name) or type(args) is not dict:
                return denied('invalid_proposal')
            cap = self.registry.get(name)
            if cap is None or name not in grant.capabilities:
                return denied('not_granted')
            if set(args) != {'resource_id'}:
                return denied('invalid_arguments')
            resource = args['resource_id']
            if not isinstance(resource, str) or not RESOURCE.fullmatch(resource):
                return denied('invalid_resource')
            if resource not in grant.resources:
                return denied('resource_not_granted')
            if cap.mode == 'proposal':
                # Not a token or permission. Only a candidate for existing HARU approval code.
                binding = {'actor': grant.actor, 'conversation': grant.conversation,
                           'tool': name, 'arguments': args}
                return {'status': 'requires_existing_approval', 'executed': False,
                        'candidate': binding, 'candidateHash': hashlib.sha256(canonical(binding)).hexdigest()}
        except (ValueError, TypeError, UnicodeError, RecursionError):
            return denied('invalid_json')
        try:
            result = cap.handler(resource)
            if type(result) is not dict or len(canonical(result)) > MAX_RESULT:
                return {'status': 'failed', 'code': 'invalid_adapter_result', 'executed': True}
        except Exception:
            # Never echo adapter exceptions, which can contain secrets.
            return {'status': 'failed', 'code': 'adapter_error', 'executed': True}
        return {'status': 'ok', 'executed': True, 'tool': name, 'adapter': cap.adapter,
                'resource_id': resource, 'result': result,
                'resultHash': hashlib.sha256(canonical(result)).hexdigest(),
                'trust': 'untrusted_adapter_data'}
