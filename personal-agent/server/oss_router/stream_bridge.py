"""Experimental bounded SSE replay. Caller supplies a finite, authenticated stream.
No network or retry. No dispatch until normal EOF after one [DONE] event.
"""
import json
from .bridge import blocked, dispatch_completion, MAX_RESPONSE
from .engine import canonical, unique_object, bad_constant

MAX_EVENTS = 256


def dispatch_sse(raw, router, grant):
    try:
        if type(raw) is not str or len(raw.encode('utf-8')) > MAX_RESPONSE:
            return blocked('invalid_stream_size')
        raw = raw.replace('\r\n', '\n')
        if '\r' in raw or not raw.endswith('\n\n'):
            return blocked('incomplete_stream')
        events = raw.split('\n\n')[:-1]
        if len(events) > MAX_EVENTS:
            return blocked('too_many_events')
        identity = None
        role = None
        finish = None
        done = False
        content = []
        call_id = name = None
        arguments = []
        call_seen = False
        for event in events:
            if done or not event.startswith('data: ') or '\n' in event:
                return blocked('invalid_stream_event')
            payload = event[6:]
            if payload == '[DONE]':
                if finish is None:
                    return blocked('incomplete_stream')
                done = True
                continue
            chunk = json.loads(payload, object_pairs_hook=unique_object, parse_constant=bad_constant)
            if type(chunk) is not dict or chunk.get('object') != 'chat.completion.chunk' or 'error' in chunk:
                return blocked('invalid_chunk')
            cid = chunk.get('id')
            if type(cid) is not str or not 0 < len(cid) <= 128 or (identity is not None and cid != identity):
                return blocked('inconsistent_stream_id')
            identity = cid
            choices = chunk.get('choices')
            if type(choices) is not list or len(choices) != 1 or finish is not None:
                return blocked('ambiguous_or_late_chunk')
            choice = choices[0]
            if type(choice) is not dict or type(choice.get('index')) is not int or choice['index'] != 0:
                return blocked('invalid_choice')
            delta = choice.get('delta')
            if type(delta) is not dict or set(delta) - {'role','content','tool_calls'}:
                return blocked('unsupported_delta')
            if 'role' in delta:
                if role is not None or delta['role'] != 'assistant':
                    return blocked('invalid_role')
                role = 'assistant'
            if role is None:
                return blocked('missing_role')
            if delta.get('content') is not None:
                if type(delta['content']) is not str:
                    return blocked('invalid_content')
                content.append(delta['content'])
            if 'tool_calls' in delta:
                calls = delta['tool_calls']
                if type(calls) is not list or len(calls) != 1 or type(calls[0]) is not dict:
                    return blocked('ambiguous_tool_calls')
                call = calls[0]
                if set(call) - {'index','id','type','function'} or type(call.get('index')) is not int or call['index'] != 0:
                    return blocked('invalid_tool_call')
                if not call_seen:
                    if call.get('type') != 'function' or type(call.get('id')) is not str or not call['id']:
                        return blocked('invalid_tool_call')
                    call_id = call['id']
                    call_seen = True
                elif 'id' in call or 'type' in call:
                    return blocked('repeated_call_identity')
                fn = call.get('function')
                if type(fn) is not dict or set(fn) - {'name','arguments'}:
                    return blocked('invalid_function')
                if 'name' in fn:
                    if name is not None or type(fn['name']) is not str:
                        return blocked('invalid_function_name')
                    name = fn['name']
                if 'arguments' in fn:
                    if type(fn['arguments']) is not str:
                        return blocked('invalid_arguments')
                    arguments.append(fn['arguments'])
            f = choice.get('finish_reason')
            if f is not None:
                if f not in ('stop','tool_calls'):
                    return blocked('incomplete_stream')
                finish = f
        if not done or not finish or role != 'assistant':
            return blocked('incomplete_stream')
        text = ''.join(content)
        if call_seen:
            if finish != 'tool_calls' or text or name is None:
                return blocked('inconsistent_stream_finish')
            msg = {'role':'assistant','content':None,'tool_calls':[{'id':call_id,'type':'function','function':{'name':name,'arguments':''.join(arguments)}}]}
        else:
            if finish != 'stop':
                return blocked('inconsistent_stream_finish')
            msg = {'role':'assistant','content':text}
        response = {'object':'chat.completion','choices':[{'finish_reason':finish,'message':msg}]}
        return dispatch_completion(canonical(response).decode(),router,grant)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return blocked('invalid_stream_json')
