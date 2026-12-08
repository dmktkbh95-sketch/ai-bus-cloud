"""Small byte-level Transformer from random initialization; local files only."""
import argparse, json, math, random
from pathlib import Path
import torch
from torch import nn

class ByteLM(nn.Module):
    def __init__(self, width=64, layers=2, context=96, heads=4):
        super().__init__()
        self.config = dict(width=width, layers=layers, context=context, heads=heads)
        self.tokens = nn.Embedding(256, width)
        self.positions = nn.Embedding(context, width)
        self.blocks = nn.TransformerEncoder(nn.TransformerEncoderLayer(width, heads, width*4, dropout=0, batch_first=True, norm_first=True), layers, enable_nested_tensor=False)
        self.out = nn.Linear(width, 256)
    def forward(self, x):
        n = x.size(1)
        if n > self.config['context']: raise ValueError('context exceeded')
        h = self.tokens(x) + self.positions(torch.arange(n, device=x.device))
        mask = torch.ones(n,n,device=x.device,dtype=torch.bool).triu(1)
        return self.out(self.blocks(h, mask=mask))

def batch(data, context, size, rng):
    ix = [rng.randrange(len(data)-context) for _ in range(size)]
    return torch.stack([data[i:i+context] for i in ix]), torch.stack([data[i+1:i+context+1] for i in ix])

def train(train_file, eval_file, output, steps=100, width=64, layers=2, context=96, seed=7):
    torch.manual_seed(seed); torch.set_num_threads(2)
    a,b = Path(train_file).read_bytes(),Path(eval_file).read_bytes()
    if a==b or min(len(a),len(b))<=context: raise ValueError('distinct train and held-out files required')
    a,b = [torch.tensor(list(s),dtype=torch.long) for s in (a,b)]
    model=ByteLM(width,layers,context); opt=torch.optim.AdamW(model.parameters(),lr=.002)
    lossfn=nn.CrossEntropyLoss(); rng=random.Random(seed)
    def evaluate(m):
        m.eval(); r=random.Random(912)
        with torch.no_grad():
            x,y=batch(b,context,16,r); return float(lossfn(m(x).reshape(-1,256),y.reshape(-1)))
    before=evaluate(model); model.train()
    for _ in range(steps):
        x,y=batch(a,context,8,rng); opt.zero_grad(); loss=lossfn(model(x).reshape(-1,256),y.reshape(-1)); loss.backward(); nn.utils.clip_grad_norm_(model.parameters(),1.0); opt.step()
    after=evaluate(model)
    output=Path(output); output.parent.mkdir(parents=True,exist_ok=True)
    torch.save({'config':model.config,'state_dict':model.state_dict()},output)
    restored=load(output)
    x,_=batch(b,context,2,random.Random(13))
    with torch.no_grad(): torch.testing.assert_close(model(x),restored(x))
    metrics={'parameters':sum(p.numel() for p in model.parameters()),'steps':steps,'train_bytes':len(a),'eval_bytes':len(b),'heldout_loss_before':before,'heldout_loss_after':after,'heldout_perplexity_after':math.exp(after),'checkpoint_reload_verified':True,'external_api_calls':0}
    print(json.dumps(metrics,indent=2)); return metrics

def load(path):
    checkpoint=torch.load(path,map_location='cpu',weights_only=True)
    model=ByteLM(**checkpoint['config']); model.load_state_dict(checkpoint['state_dict']); return model.eval()

@torch.no_grad()
def generate(model,prompt,max_new=80):
    data=list(prompt.encode('utf-8')) or [10]
    for _ in range(max_new):
        x=torch.tensor([data[-model.config['context']:]],dtype=torch.long)
        data.append(int(model(x)[0,-1].argmax()))
    return bytes(data).decode('utf-8',errors='replace')

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('train');p.add_argument('eval');p.add_argument('output');p.add_argument('--steps',type=int,default=100);args=p.parse_args()
    train(args.train,args.eval,args.output,args.steps)
