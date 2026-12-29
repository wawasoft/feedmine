"""Offline per-item topic voting, independent of the first-pass centroid model."""
from collections import Counter
from pathlib import Path
import argparse,hashlib,json,sqlite3,zlib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.svm import LinearSVC
from scripts.expansion.deep import distinct,original,pending
from scripts.expansion.topics import training
from scripts.expansion.review import save

def consensus(labels,total):
    counts=Counter(x for x in labels if x)
    if not counts:return None
    name,n=counts.most_common(1)[0]
    other=counts.most_common(2)[1][1] if len(counts)>1 else 0
    return (name,n) if n>=max(4,total*.4,2*other) else None

def train(catalog,out):
    examples=list(training(catalog))
    test=[];train_rows=[]
    for label,doc,tags in examples:
        if hashlib.sha256(doc.encode()).digest()[0]<25:test.append((label,doc))
        else:train_rows.append((label,doc))
    labels,docs=zip(*train_rows)
    vec=TfidfVectorizer(min_df=4,max_df=.45,max_features=75000,stop_words='english',sublinear_tf=True,ngram_range=(1,2))
    clf=LinearSVC(C=.85,dual=True,random_state=73,class_weight='balanced')
    clf.fit(vec.fit_transform(docs),labels)
    y,hold=zip(*test)
    guesses=clf.predict(vec.transform(hold))
    stats={'training':len(labels),'test':len(y),'metadata_matches':int((guesses==y).sum())}
    (out/'benchmark.json').write_text(json.dumps(stats,indent=2)+'\n')
    print(stats,flush=True)
    return vec,clf

def score(model,block):
    vec,clf=model
    docs=[x[0]+' '+x[0]+' '+x[3] for _,items in block for x in items]
    if not docs:return [(i,0,'',0) for i,_ in block]
    m=vec.transform(docs)
    scores=clf.decision_function(m)
    top=np.partition(scores,-2,axis=1)[:,-2:]
    valid=(top[:,1]-top[:,0]>=.15)&(m.getnnz(axis=1)>=4)
    labels=iter([str(label) if ok else '' for label,ok in zip(clf.classes_[scores.argmax(axis=1)],valid)])
    results=[]
    for i,items in block:
        choice=consensus([next(labels) for _ in items],len(items))
        results.append((i,len(items),*(choice or ('',0))))
    return results

def run(root,report,catalog,followup):
    out=root/'deep'
    model=train(catalog,out)
    rows=pending(report)
    if followup:
        db=sqlite3.connect(out/'more.sqlite')
        feeds=((i,json.loads(zlib.decompress(body))) for i,body in db.execute('select id,body from more where error is null order by id'))
    else:
        feeds=((i,a) for i,_,a in original(root,rows))
    block=[];records=[]
    for i,a in feeds:
        block.append((i,distinct(a['items'])))
        if len(block)==250:
            records.extend(score(model,block));block=[]
    if block:records.extend(score(model,block))
    save(out/('extended-votes.csv' if followup else 'votes.csv'),[dict(input_id=i,articles=n,topic=t,votes=v) for i,n,t,v in records])
    print(len(records),sum(bool(x[2]) for x in records),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    for k in ['root','report','catalog']:p.add_argument(k,type=Path)
    p.add_argument('--followup',action='store_true')
    a=p.parse_args()
    run(a.root.resolve(),a.report,a.catalog,a.followup)
