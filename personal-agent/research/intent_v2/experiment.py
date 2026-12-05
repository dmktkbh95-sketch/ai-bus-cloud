"""Offline synthetic Korean intent benchmark; no execution authorization."""
import json, hashlib, random, unicodedata, time
from pathlib import Path
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer, HashingVectorizer
from sklearn.pipeline import FeatureUnion, make_pipeline
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, confusion_matrix
import torch
from torch import nn
ROOT=Path(__file__).parent
LABELS=['memo_search','schedule_create','schedule_cancel','draft']
# New human-authored families; fixed before training. No old validation/test rows.
PATTERNS={
 'train':[
 ['{x} 써 둔 내용 다시 볼래','{x} 관련 기록 불러와','지난번 {x} 메모 읽어 줘','노트에 남긴 {x} 보여줘','{x} 기억해 둔 내용 검색','저장해 둔 {x} 글 확인해','{x}라고 적어 놓은 기록 있나','예전 기록에서 {x} 찾기','{x} 메모 내용을 조회해','{x} 관련 저장 노트 꺼내','기록 중에 {x} 언급된 부분 찾아','전에 남긴 {x} 글 보여줄래'],
 ['{x} 약속 새로 잡자','{x} 달력에 적어 넣어 줘','{x} 일정을 하나 만들어','다음 일정으로 {x} 등록','{x} 할 시간을 예약해','캘린더에 {x} 약속 추가','{x} 계획을 일정에 올려','{x} 시간 정해서 달력에 넣기','{x} 일정 새 항목 만들어','스케줄에 {x} 잡아 놓자','{x} 만남 일정 생성해','달력 빈 시간에 {x} 등록해'],
 ['잡혀 있는 {x} 일정 빼줘','{x} 약속은 철회할게','기존 {x} 캘린더 항목 삭제','예약된 {x} 일정 없애 줘','{x} 스케줄 취소 부탁','달력에서 {x} 약속 제거','{x} 만남 없던 걸로 해줘','등록된 {x} 계획 지워','더는 {x} 일정 필요 없어 빼','{x} 약속을 취소 처리해','전에 넣은 {x} 일정 삭제','캘린더의 {x} 일정 내려 줘'],
 ['{x} 안내 메시지 글만 써','{x} 회신 문안 준비해','보낼 {x} 메일 초안 작성','{x} 설명하는 문장 만들어','{x} 문자 내용만 적어 줘','{x} 답변 문구 정리해','{x} 전달할 이메일 작성해','{x} 안내 글 초안 부탁','{x} 관련 상대에게 할 말 써','발송 말고 {x} 메시지 작성','{x} 공지문 문장 구성해','{x} 답장 글을 먼저 준비'] ],
 'val':[
 ['{x}에 대해 저장한 문장 다시 읽자','예전 노트에서 {x} 정보 좀 꺼내','{x} 적힌 기록 있으면 보여','어디에 {x}라고 남겼는지 확인'],
 ['새 약속으로 {x} 달력에 반영해','{x} 시간 하나 확보해서 일정 생성','{x} 할 거니까 스케줄 잡아','{x} 캘린더에 신규 등록 부탁'],
 ['{x} 잡아둔 시간은 이제 지워','이전에 예약했던 {x} 없애자','{x} 약속 철회해서 달력 정리','{x} 일정 항목 더는 필요 없으니 삭제'],
 ['{x} 전달 문장만 미리 준비해','{x} 내용으로 공지 글 작성 부탁','{x}에게 할 답장 문구만 짜줘','전송하지 말고 {x} 안내문 써'] ],
 'test':[
 ['{x} 관련해서 지난번 남겨 놓은 내용 뭐였지','내가 적어 놓은 것 중 {x} 부분만 다시 확인할래','{x}이라고 기록한 게 있다면 꺼내 주겠어','저번 노트에 {x} 내용이 있는지 알려줘'],
 ['{x} 하는 걸 새 약속으로 올려 줄래','달력 한 칸을 {x}에 할당하자','앞으로 {x} 진행할 시간 잡아 놓을래','{x}도 빠뜨리지 말고 캘린더에 반영하자'],
 ['{x}은 안 가기로 했으니 잡힌 약속 풀어 줘','기존 달력에 있는 {x} 건은 없던 일로 하자','{x} 일정은 이제 진행 안 하니까 제외해','예약해 둔 {x} 건이 더는 유효하지 않아 정리해'],
 ['{x} 건 상대방에게 설명할 글을 일단 만들어 놔','{x}에 관해 전달할 표현을 몇 문장 준비해','실제로 전송하진 말고 {x} 답신 내용만 구성해','{x} 얘기를 어떻게 전달할지 문안부터 잡자'] ]}
ENT={'train':['청담 연습','오렌지 기획','유리 공방','수풀 탐방','백합 상담','녹음 점검','모형 전시','북쪽 산책'], 'val':['자작 행사','수정 회의','등대 방문','물결 연구'], 'test':['비단 수업','호수 점검','참새 모임','노을 계획','풀잎 행사','연못 상담']}
def norm(s): return ''.join(unicodedata.normalize('NFKC',s).split())
def jamo(s): return unicodedata.normalize('NFD',s)
def build():
    result={}
    for split, groups in PATTERNS.items():
        result[split]=[dict(id=f'{split}-{i}-{j}-{k}',family=f'{split}-{i}-{j}',text=t.format(x=x),intent=i) for i, group in enumerate(groups) for j,t in enumerate(group) for k,x in enumerate(ENT[split])]
    # Exact normalized skeleton and entity disjointness; semantic independence not asserted.
    sets={s:{norm(t) for group in g for t in group} for s,g in PATTERNS.items()}
    for i,s in enumerate(sets):
        for t in list(sets)[i+1:]:
            assert not sets[s]&sets[t] and not set(ENT[s])&set(ENT[t])
    return result

def scores(rows,pred):
    y=[r['intent'] for r in rows]; correct=[a==b for a,b in zip(y,pred)]
    fam={}
    for r,c in zip(rows,correct): fam.setdefault(r['family'],[]).append(c)
    return dict(rows=len(y),correct=sum(correct),accuracy=sum(correct)/len(y),macro_f1=float(f1_score(y,pred,labels=list(range(4)),average='macro',zero_division=0)),families=len(fam),all_correct_families=sum(all(v) for v in fam.values()),confusion=confusion_matrix(y,pred,labels=list(range(4))).tolist())

class MLP(nn.Module):
    def __init__(self):
        super().__init__(); self.net=nn.Sequential(nn.Linear(2048,256),nn.ReLU(),nn.Linear(256,64),nn.ReLU(),nn.Linear(64,4))
    def forward(self,x): return self.net(x)

def main():
    torch.set_num_threads(2); torch.manual_seed(42); np.random.seed(42)
    folds=build(); train=folds['train']; X=[r['text'] for r in train]; y=[r['intent'] for r in train]
    # Fixed comparison, no model/threshold choice on test.
    char=make_pipeline(TfidfVectorizer(analyzer='char',ngram_range=(2,4),sublinear_tf=True),LogisticRegression(C=4,max_iter=500,random_state=42))
    hybrid=make_pipeline(FeatureUnion([('char',TfidfVectorizer(analyzer='char',ngram_range=(2,4),sublinear_tf=True)),('jamo',TfidfVectorizer(analyzer='char',preprocessor=jamo,ngram_range=(3,6),sublinear_tf=True)),('word',TfidfVectorizer(analyzer='word',ngram_range=(1,2),token_pattern=r'(?u)\b\w+\b',sublinear_tf=True))]),LogisticRegression(C=4,max_iter=500,random_state=42))
    hv=HashingVectorizer(analyzer='char',ngram_range=(2,4),n_features=2048,alternate_sign=False,norm='l2')
    tx=torch.tensor(hv.transform(X).toarray(),dtype=torch.float32); ty=torch.tensor(y)
    m=MLP(); opt=torch.optim.AdamW(m.parameters(),lr=.002)
    for _ in range(30):
        for ix in torch.randperm(len(ty)).split(64):
            loss=nn.functional.cross_entropy(m(tx[ix]),ty[ix]); opt.zero_grad(); loss.backward(); opt.step()
    m.eval(); char.fit(X,y); hybrid.fit(X,y)
    import joblib
    joblib.dump(char,ROOT/'char.joblib'); joblib.dump(hybrid,ROOT/'hybrid.joblib'); torch.save(m.state_dict(),ROOT/'mlp.pt')
    report={'scope':'synthetic intent-only comparison, fixed folds, no actual user/generalization or authorization claims','seed':42,'families':{s:len({r['family'] for r in v}) for s,v in folds.items()},'train_rows':len(train),'mlp_parameters':sum(p.numel() for p in m.parameters()),'models':{},'external_api_calls':0}
    for s,rows in folds.items():
        (ROOT/f'{s}.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf8')
    for name,model in [('char',char),('hybrid',hybrid),('mlp',m)]:
        report['models'][name]={}
        for s in ['val','test']:
            rows=folds[s]; texts=[r['text'] for r in rows]
            if name=='mlp':
                with torch.no_grad(): prob=m(torch.tensor(hv.transform(texts).toarray(),dtype=torch.float32)).softmax(-1).numpy()
            else: prob=model.predict_proba(texts)
            pred=prob.argmax(1).tolist(); report['models'][name][s]=scores(rows,pred)
            (ROOT/f'{name}-{s}-predictions.jsonl').write_text(''.join(json.dumps(dict(id=r['id'],family=r['family'],gold=r['intent'],prediction=p,probabilities=q.tolist()),ensure_ascii=False)+'\n' for r,p,q in zip(rows,pred,prob)))
    (ROOT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)); print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=='__main__': main()
