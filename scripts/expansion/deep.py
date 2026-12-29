"""Second reading of the frozen, pending portion of the December survey."""
import argparse,asyncio,json,sqlite3,ssl,time,zlib
from collections import defaultdict
from pathlib import Path
import aiohttp,certifi
from scripts.expansion.collect import checked_socket,fetch,parse,sid
from scripts.expansion.review import csvrows

def needs_more(items):
    return sum(len(r[3])>=400 for r in items)>=3

def expanded(data):
    return parse(data,extended=True)

def distinct(items):
    links=set();texts=set();result=[]
    for item in items:
        title,url,_,body=item
        if not url.startswith(('https://','http://')):continue
        try:key=sid(url)
        except ValueError:continue
        text=' '.join((title or body[:150]).casefold().split())
        if not text or not key or key in links or text in texts:continue
        links.add(key);texts.add(text);result.append(item)
    return result

def pending(report):
    done={r['input_id'] for r in csvrows(report/'multilingual/decisions.csv')}
    rows={}
    for p in [report/'second.csv',*sorted(report.glob('wave*.csv'))]:
        for r in csvrows(p):
            i=r['input_id']
            if i in rows:raise ValueError('duplicate')
            if r['decision'] not in ('preview','fetch') and i not in done:
                rows[i]=dict(r,batch=p.stem)
    if len(rows)!=55458:raise ValueError('unexpected pending set')
    return rows

def original(root,rows):
    db=sqlite3.connect((root/'queue.sqlite').as_uri()+'?mode=ro',uri=True)
    for i,t,raw in db.execute('select id,started,result from attempts where rowid in (select min(rowid) from attempts group by id) order by id'):
        if i in rows:
            a=json.loads(raw)
            if sid(a['chain'][-1])!=rows[i]['final_id']:raise ValueError(i)
            yield i,t,a
    db.close()

async def collect(root,report):
    rows=pending(report)
    dest=root/'deep'
    dest.mkdir(exist_ok=True)
    db=sqlite3.connect(dest/'more.sqlite')
    db.executescript('pragma journal_mode=wal;pragma synchronous=NORMAL;create table if not exists more(id text primary key,started real,error text,body blob);')
    done={i for i, in db.execute('select id from more')}
    jobs=[(i,a['chain'][-1]) for i,_,a in original(root,rows) if needs_more(a['items']) and i not in done]
    print(len(jobs),flush=True)
    jobs=iter(jobs);locks=defaultdict(asyncio.Lock)
    conn=aiohttp.TCPConnector(socket_factory=checked_socket,ssl=ssl.create_default_context(cafile=certifi.where()))
    async with aiohttp.ClientSession(connector=conn,cookie_jar=aiohttp.DummyCookieJar(),timeout=aiohttp.ClientTimeout(total=14,connect=6),headers={'User-Agent':'FeedMine/1.0 RSS catalog review (+https://github.com/wawasoft/feedmine)'}) as client:
        async def worker():
            for i,url in jobs:
                t=time.time()
                data=await fetch(client,url,locks,parser=expanded)
                with db:db.execute('insert into more values(?,?,?,?)',(i,t,data.get('error'),zlib.compress(json.dumps(data,ensure_ascii=False).encode(),1)))
        await asyncio.gather(*(worker() for _ in range(40)))
    db.close()

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    p.add_argument('report',type=Path)
    args=p.parse_args()
    asyncio.run(collect(args.root.resolve(),args.report))
