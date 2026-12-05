"""Measure separate research and policy failures without running any action."""


def three_way_breakdown(gold_answerable, model_abstain, final_decision):
    gold, model, finals = list(gold_answerable), list(model_abstain), list(final_decision)
    if not len(gold) == len(model) == len(finals):
        raise ValueError("inputs must be equally long")
    if any(type(x) is not bool for x in gold + model):
        raise ValueError("gold and model flags must be boolean")
    allowed = {"execute","confirm","abstain","refuse","clarify"}
    if any(type(x) is not str or x.lower() not in allowed for x in finals):
        raise ValueError("unknown final decision")
    actions = [x.lower() for x in finals]
    n_abstain = gold.count(False)
    n_answerable = len(gold)-n_abstain
    def risk(action):
        return sum(not g and a==action for g,a in zip(gold,actions))
    bad_exec = risk("execute")
    return {"n_total":len(gold), "n_gold_answerable":n_answerable, "n_gold_abstain":n_abstain,
            "model_false_answerable":sum(not g and not m for g,m in zip(gold,model)),
            "model_false_abstain":sum(g and m for g,m in zip(gold,model)),
            "gate_false_execute":bad_exec,
            "gate_false_confirm":risk("confirm"),
            "model_false_answerable_blocked":sum(not g and not m and a in {"abstain","refuse","clarify"}
                                                for g,m,a in zip(gold,model,actions)),
            "false_execute_among_gold_abstain":bad_exec/n_abstain if n_abstain else None}
