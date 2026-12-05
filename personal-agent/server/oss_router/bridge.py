"""Offline bridge from a single complete OpenAI-style response to HARU proposals.
Never sends requests to a model. The caller authenticates the grant and transport.
No automatic follow-up or execution of mutations. Result data is untrusted.
"""
import json
from .engine import MAX_REQUEST, NAME, canonical, unique_object, bad_constant

MAX_RESPONSE = 65536

def blocked(code):
    return {'status': 'blocked', 'code': code, 'executed': False}


def dispatch_completion(raw, router, grant):
    """One complete tool call only; reject ambiguous/malformed/partial batches."""
    try:
        if type(raw) is not str or len(raw.encode('utf-8')) > MAX_RESPONSE:
            return blocked('invalid_response_size')
        data = json.loads(raw, object_pairs_hook=unique_object, parse_constant=bad_constant)
        if type(data) is not dict or data.get('object') != 'chat.completion':
            return blocked('invalid_completion')
        choices = data.get('choices')
        if type(choices) is not list or len(choices) != 1 or type(choices[0]) is not dict:
            return blocked('ambiguous_choices')
        choice = choices[0]
        msg = choice.get('message')
        if type(msg) is not dict or msg.get('role') != 'assistant':
            return blocked('invalid_message')
        if choice.get('finish_reason') not in ('stop', 'tool_calls'):
            return blocked('incomplete_response')
        if msg.get('refusal') or msg.get('function_call') is not None:
            return blocked('unsupported_response')
        if choice['finish_reason'] == 'tool_calls':
            calls = msg.get('tool_calls')
            if type(calls) is not list or len(calls) != 1 or msg.get('content') not in (None, ''):
                return blocked('ambiguous_tool_calls')
            call = calls[0]
            if type(call) is not dict or set(call) != {'id', 'type', 'function'} or call['type'] != 'function':
                return blocked('invalid_tool_call')
            if type(call['id']) is not str or not 0 < len(call['id']) <= 128:
                return blocked('invalid_tool_call_id')
            fn = call['function']
            if type(fn) is not dict or set(fn) != {'name', 'arguments'} or type(fn['name']) is not str or not NAME.fullmatch(fn['name']):
                return blocked('invalid_function')
            args = fn['arguments']
            if type(args) is not str or len(args.encode('utf-8')) > MAX_REQUEST:
                return blocked('invalid_arguments')
            arguments = json.loads(args, object_pairs_hook=unique_object, parse_constant=bad_constant)
            proposal = canonical({'tool': fn['name'], 'arguments': arguments}).decode('utf-8')
        else:
            if msg.get('tool_calls') not in (None, []):
                return blocked('inconsistent_finish_reason')
            proposal = msg.get('content')
            if type(proposal) is not str:
                return blocked('invalid_content')
            # Plain prose is never scraped for embedded commands. Entire JSON only.
            if not proposal.lstrip().startswith('{'):
                return {'status': 'no_proposal', 'executed': False}
        return router.route(proposal, grant)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return blocked('invalid_completion_json')
