"""Independent checks of language, editorial terms, access and repeated items."""
import argparse,json,sqlite3,zlib,re,hashlib
from pathlib import Path
from collections import Counter,defaultdict
import ahocorasick,pycld2
from scripts.expansion.topics import training
from scripts.expansion.evidence import VOCAB
from scripts.expansion.deep import original,pending,distinct
from scripts.expansion.review import save
from scripts.expansion.screen import POLICY
from scripts.expansion.reading import consensus

def language(text):
    if len(text)<100:return 'und'
    try:
        ok,_,details=pycld2.detect(re.sub(r'[\x00-\x1f]',' ',text),isPlainText=True)
    except pycld2.error:return 'und'
    code=details[0][1].split('-')[0]
    return code if ok and details[0][2]>=80 else 'und'

EXTRA={
'Software & Computing':'''open source|unit testing|testing framework|source code|programming language|data structure|software engineering|developer tools|code review|web development|database|database server|machine learning|neural network|language model|deep learning|artificial intelligence|github actions|visual studio|web application|web apps|distributed systems|package manager|command line|cloud computing|android studio|gitlab|ansible|terraform|aws|nginx|emacs|neovim|typescript|node.js|javascript|webassembly|tensorflow|pytorch|vscode|golang|kotlin|react native|swiftui|vue.js|tailwind|css|laravel|rails|django|flask|dotnet|asp.net|csharp|cpp|c++|rust|compiler|compilers|debugging|refactoring|codebase|algorithms|backend|frontend|full stack|api|apis|containers|container images|linux kernel|bash|unix|ubuntu|arch linux|fedora|nixos|freebsd|raspberry pi|macos|swift|ios|xcode|android|github|postgres|mysql|sqlite|redis|databases|html|http|https|dns|tls|tcp|ipv6|llms|chatgpt|generative ai|claude code|coding agents|ai agents|prompt engineering|ollama|openai|llm|gpt|chatbots|cybersecurity|malware|vulnerability|vulnerabilities|encryption|cryptography|passwords|passkeys|ransomware|hacking|infosec|patches|serverless|devops|programmer|developers|compiler|debugger|coding|programming|source control|microservices|dockerfile|web server|websites|plugins|static site|hugo|jekyll|web browsers|firefox|chromium|browser extensions|javascript framework|systemd|kubernetes|k8s|helm charts|continuous integration|pull requests|version control|virtual machines|virtualization''',
'Visual Arts':'photograph|photographs|photographer|photography|photojournalism|film photography|black and white photography|street photography|portrait photography|landscape photography|lightroom|aperture|fujifilm|leica|nikon|shutter speed|photo editing|digital art|printmaking|watercolour|watercolor|painting|paintings|acrylic|oil painting|gallery|galleries|drawing|drawings|sketch|sketches|artwork|exhibition|exhibitions|canvas|sculpture',
'Video Games':'playstation|xbox|nintendo switch|steam deck|ps4|ps5|nintendo|gameplay|gaming|game developer|game development|video games|video game|videogames|game pass|indie games|godot|unity engine|unreal engine|speedrun|zelda|minecraft|dlc',
'Books & Literature':'book review|book reviews|fiction|nonfiction|non-fiction|novel|novelist|novels|poetry|poems|poets|literary|literature|memoir|short stories|book club|bookstore|publishing|publishers|audiobooks|paperback|hardcover|reading list',
'Architecture & Design':'typography|typeface|typefaces|fonts|graphic design|branding|graphic designer|interior design|architects|residential architecture|facade|architecture studio',
'Cooking & Recipes':'recipes|ingredients|baking|sourdough|preheat|cookbook|oven|tablespoon|teaspoon|flour|olive oil|garlic|onion|butter|dough|simmer|skillet|pasta|salad|roast|soup|chicken|beef|bake|vanilla|cinnamon|vegan recipes',
'Music':'new album|albums|debut album|tracks|record label|songs|vocalist|musicians|concerts|guitarist|songwriter|songwriting|rock band|bands|tour dates|vinyl|bandcamp|spotify|orchestral|composer|symphony|classical music|live music|music video|music festival',
'Film & Television':'films|film festival|cinematography|filmmaker|documentary|netflix|hbo|movie review|movies|television series|screenplay|screenwriter|trailer|cinema',
'Collecting & Hobbies':'knitting|knit|crochet|yarn|stitches|embroidery|quilting|quilts|sewing|miniatures|model trains|model railway|model railroading|model railroad',
'Work & Productivity':'task management|time management|productivity|personal knowledge management|knowledge management|note taking|note-taking|zettelkasten|obsidian|roam research|getting things done',
'Business & Entrepreneurship':'founders|founder|startup|startups|saas|venture capital|entrepreneurs|entrepreneurship|fundraising|customer acquisition|product management|business strategy|angel investing|digital marketing|search engine optimization|seo|keyword research|marketing strategy|email marketing',
'Tabletop & Puzzles':'board game|board games|tabletop|dungeons and dragons|pathfinder|tabletop rpg|dungeon master|chess|grandmaster|chessboard|chess opening|sudoku|crossword|crosswords|puzzles',
}
STOP=set('news book books politics government science writing life culture people live history education show radio interviews comedy community video videos politics world podcast podcasts business work design learning travel art audio technology tech interview health society industry media reviews review professional open english series stories story analysis event events performance personal sports talks games tips information youtube updates'.split())
def norm(x):return ' '.join(re.findall(r'[\w+#]+',x.casefold()))
class Signals:
    def __init__(self,training_rows):
        counts=defaultdict(Counter)
        for sub,_,tags in training_rows:
            for tag in set(tags.split(',')):
                t=norm(tag)
                if len(t)>=4 and t.isascii() and len(t.split())<=4:counts[t][sub]+=1
        lex={}
        for t,c in counts.items():
            sub,n=c.most_common(1)[0]
            if n>=6 and n>=.75*c.total() and t not in STOP:lex[t]=(sub,t)
        for t,(sub,name) in VOCAB.items():
            if t.isascii() and len(t)>2 and t not in STOP:lex[norm(t)]=(sub,name)
        for sub,terms in EXTRA.items():
            for t in terms.split('|'):lex[norm(t)]=(sub,t)
        self.ac=ahocorasick.Automaton()
        for t,pair in lex.items():self.ac.add_word(' '+t+' ',pair)
        self.ac.make_automaton()
    def vote(self,texts):
        votes=Counter();tags=defaultdict(Counter)
        for text in dict.fromkeys(texts):
            found={pair for _,pair in self.ac.iter(' '+norm(text)+' ')}
            votes.update(sorted({sub for sub,t in found}))
            for sub,t in sorted(found):tags[sub][t]+=1
        result=consensus(list(votes.elements()),len(texts))
        if not result:return None
        sub,n=result
        terms=[]
        for t,num in tags[sub].most_common():
            if any(t.lower().removesuffix('s') in old.lower().removesuffix('s') or old.lower().removesuffix('s') in t.lower().removesuffix('s') for old in terms):continue
            if num>=2 or len(terms)>=2:terms.append(t)
            if len(terms)>=5:break
        if len(terms)<3:return None
        return sub,n,terms

ACCESS=re.compile(r'\b(?:paid subscribers?|members only|paying members|subscriber exclusive|subscribe to (?:read|unlock|continue)|exclusive to subscribers|contenido exclusivo|solo para suscriptores|exclusivo para assinantes|assine para ler|nur für abonnenten|réservé aux abonnés)\b|付费阅读|付費閱讀|订阅后可读',re.I)
COMMERCIAL=re.compile(r'\b(?:sponsored post|buy now|discount code|add to cart|checkout now|free shipping|press release|promotional code|coupon code|cupom de desconto|compre agora|envío gratis|code promo)\b|优惠码|折扣码',re.I)
UNSAFE=re.compile(r'\b(?:xxx|casino|gambling|pornhub|xvideos|betting|poker bonus|slot gacor|iptv|cracked software|free (?:medical )?ebooks|warez|togel|libgen|download (?:pdf|mp3)|apostas online|cassino|porno|pornografia|casinos|apuestas deportivas)\b|博彩|破解|色情|賭博',re.I)

def check(a,model):
    items=distinct(a['items'])
    titles=[x[0] for x in items]
    docs=[x[0]+' '+x[3] for x in items]
    alltext=' '.join([a['title'],a['description']]+[x[0]+' '+x[3] for x in a['items']])
    sub,n,tags=model.vote(docs) or ('',0,[])
    title_vote=model.vote(titles)
    if (title_vote and title_vote[0]!=sub) or (not title_vote and n<max(5,.6*len(items))):
        sub,n,tags='',0,[]
    return dict(articles=len(items),language=language(' '.join(s[:500] for s in docs)),term_topic=sub,term_hits=n,tags=', '.join(tags),risk='policy' if UNSAFE.search(alltext) or POLICY.search(alltext) else 'access' if ACCESS.search(alltext) else 'promotion' if COMMERCIAL.search(alltext) else '')

if __name__=='__main__':
    p=argparse.ArgumentParser()
    for k in ['root','report','catalog']:p.add_argument(k,type=Path)
    p.add_argument('--followup',action='store_true')
    a=p.parse_args()
    out=a.root/'deep'
    model=Signals(training(a.catalog))
    if a.followup:
        db=sqlite3.connect(out/'more.sqlite')
        feeds=((i,json.loads(zlib.decompress(body))) for i,body in db.execute('select id,body from more where error is null order by id'))
    else:feeds=((i,data) for i,_,data in original(a.root.resolve(),pending(a.report)))
    rows=[dict(input_id=i,**check(data,model)) for i,data in feeds]
    save(out/('extended-checks.csv' if a.followup else 'checks.csv'),rows)
    print(len(rows),sum(bool(r['term_topic']) for r in rows))
