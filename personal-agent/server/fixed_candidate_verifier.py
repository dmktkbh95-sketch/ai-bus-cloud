"""Actual fixed-case semantic verifier for a deliberately tiny Python subset.

No exec/eval/compile, imports, arbitrary Python execution, subprocess, file or
network access from candidate code. This is a restricted AST interpreter, NOT
a general-purpose OS sandbox. Only pure bounded integer/boolean functions are
accepted. The host pins the complete test catalog independently of model output.
"""
import ast
import re
from dataclasses import dataclass
import autonomous_dev as dev

LIMIT = 10**12
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
SHA = re.compile(r"[a-f0-9]{64}")

def scalar(v):
    if type(v) not in (int,bool) or abs(v)>LIMIT:
        raise ValueError("scalar_out_of_bounds")
    return v

def integer(v):
    if type(v) is not int:
        raise ValueError("integer_required")
    return scalar(v)

def boolean(v):
    if type(v) is not bool:
        raise ValueError("boolean_required")
    return v

@dataclass(frozen=True)
class Case:
    args: tuple
    expected: object

@dataclass(frozen=True)
class Suite:
    task_digest: str
    function: str
    arity: int
    cases: tuple

    def payload(self):
        if not isinstance(self.task_digest,str) or not SHA.fullmatch(self.task_digest):
            raise ValueError("invalid_task_digest")
        if not isinstance(self.function,str) or not NAME.fullmatch(self.function):
            raise ValueError("invalid_function")
        if type(self.arity) is not int or not 1<=self.arity<=4:
            raise ValueError("invalid_arity")
        if not isinstance(self.cases,tuple) or not 3<=len(self.cases)<=64:
            raise ValueError("fixed_cases_required")
        rows=[]
        seen=set()
        for c in self.cases:
            if not isinstance(c,Case) or not isinstance(c.args,tuple) or len(c.args)!=self.arity:
                raise ValueError("invalid_case")
            args=[scalar(v) for v in c.args]
            key=dev.canonical(args)
            if key in seen:raise ValueError("duplicate_case")
            seen.add(key)
            rows.append({"args":args,"expected":scalar(c.expected)})
        return {"task_digest":self.task_digest,"function":self.function,
                "arity":self.arity,"cases":rows}

def catalog_digest(suites):
    if not isinstance(suites,(tuple,list)) or not 1<=len(suites)<=256:
        raise ValueError("invalid_catalog")
    rows=[s.payload() for s in suites]
    if len({r["task_digest"] for r in rows})!=len(rows):
        raise ValueError("duplicate_suite")
    return dev.digest(dev.canonical(sorted(rows,key=lambda r:r["task_digest"])))

ALLOWED = (ast.Expression,ast.Constant,ast.Name,ast.Load,ast.BinOp,ast.UnaryOp,
           ast.BoolOp,ast.Compare,ast.IfExp,ast.Add,ast.Sub,ast.Mult,ast.FloorDiv,
           ast.Mod,ast.USub,ast.UAdd,ast.Not,ast.And,ast.Or,ast.Eq,ast.NotEq,
           ast.Lt,ast.LtE,ast.Gt,ast.GtE)

def parse_candidate(code,name,arity):
    tree=ast.parse(dev.bounded(code,4096),mode="exec")
    if len(tree.body)!=1 or type(tree.body[0]) is not ast.FunctionDef:
        raise ValueError("one_pure_function_required")
    f=tree.body[0]
    a=f.args
    if f.name!=name or f.decorator_list or f.returns is not None or f.type_comment or getattr(f,"type_params",[]) or a.posonlyargs or a.kwonlyargs or a.defaults or a.kw_defaults or a.vararg or a.kwarg or len(a.args)!=arity:
        raise ValueError("signature_mismatch")
    names=[arg.arg for arg in a.args]
    if len(set(names))!=arity or any(not NAME.fullmatch(arg.arg) or arg.annotation is not None or arg.type_comment for arg in a.args):
        raise ValueError("invalid_parameters")
    if len(f.body)!=1 or type(f.body[0]) is not ast.Return or f.body[0].value is None:
        raise ValueError("single_return_required")
    expr=f.body[0].value
    nodes=list(ast.walk(expr))
    if len(nodes)>96:raise ValueError("expression_too_complex")
    for node in nodes:
        if not isinstance(node,ALLOWED):raise ValueError("unsupported_syntax")
        if isinstance(node,ast.Name) and node.id not in names:raise ValueError("unbound_name")
        if isinstance(node,ast.Constant):scalar(node.value)
        if isinstance(node,ast.Compare) and len(node.ops)!=1:raise ValueError("single_comparison_required")
    return names,expr

def evaluate(node, env, depth=0):
    if depth>24:raise ValueError("expression_depth")
    def child(n):return evaluate(n,env,depth+1)
    if isinstance(node,ast.Constant):return scalar(node.value)
    if isinstance(node,ast.Name):return env[node.id]
    if isinstance(node,ast.BinOp):
        a,b=integer(child(node.left)),integer(child(node.right))
        op=type(node.op)
        if op is ast.Add:return scalar(a+b)
        if op is ast.Sub:return scalar(a-b)
        if op is ast.Mult:return scalar(a*b)
        if op is ast.FloorDiv:return scalar(a//b)
        if op is ast.Mod:return scalar(a%b)
    if isinstance(node,ast.UnaryOp):
        if isinstance(node.op,ast.Not):return not boolean(child(node.operand))
        v=integer(child(node.operand))
        return scalar(-v if isinstance(node.op,ast.USub) else v)
    if isinstance(node,ast.BoolOp):
        for v in node.values:
            b=boolean(child(v))
            if isinstance(node.op,ast.And) and not b:return False
            if isinstance(node.op,ast.Or) and b:return True
        return isinstance(node.op,ast.And)
    if isinstance(node,ast.Compare):
        a,b=child(node.left),child(node.comparators[0])
        op=type(node.ops[0])
        if type(a) is not type(b):raise ValueError("comparison_type")
        if op is ast.Eq:return a==b
        if op is ast.NotEq:return a!=b
        a,b=integer(a),integer(b)
        if op is ast.Lt:return a<b
        if op is ast.LtE:return a<=b
        if op is ast.Gt:return a>b
        if op is ast.GtE:return a>=b
    if isinstance(node,ast.IfExp):
        return child(node.body if boolean(child(node.test)) else node.orelse)
    raise ValueError("unsupported_expression")

class FixedCandidateVerifier:
    def __init__(self,suites,*,trusted_digest):
        if catalog_digest(suites)!=trusted_digest:
            raise PermissionError("test_catalog_digest_mismatch")
        self._suites={s.task_digest:s.payload() for s in suites}
        self._digest=trusted_digest

    def __call__(self,task,candidate,candidate_digest):
        if not isinstance(candidate,str) or dev.digest(candidate)!=candidate_digest:
            raise ValueError("candidate_digest_mismatch")
        # The catalog is bound to the exact approved task, source, base and acceptance.
        payload=dev.ReviewedTask(**task).payload()
        task_digest=dev.digest(dev.canonical(payload))
        suite=self._suites.get(task_digest)
        if suite is None:raise PermissionError("fixed_suite_not_approved")
        try:
            names,expression=parse_candidate(candidate,suite["function"],suite["arity"])
            results=[]
            for case in suite["cases"]:
                value=scalar(evaluate(expression,dict(zip(names,case["args"]))))
                ok=type(value) is type(case["expected"]) and value==case["expected"]
                results.append({"actual":value,"pass":ok})
            passed=sum(r["pass"] for r in results)
        except (ValueError,SyntaxError,ArithmeticError,RecursionError):
            results=[]
            passed=0
        total=len(suite["cases"])
        evidence={"mode":"restricted_ast_v1","catalog_digest":self._digest,
                  "task_digest":task_digest,"candidate_digest":candidate_digest,
                  "suite_digest":dev.digest(dev.canonical(suite)),"results":results,
                  "passed":passed,"total":total}
        return {"ok":passed==total,"candidate_digest":candidate_digest,
                "receipt_digest":dev.digest(dev.canonical(evidence)),
                "isolated":True,"network_disabled":True,"fixed_tests":True,
                "execution_mode":"restricted_ast_v1","passed":passed,"total":total}
