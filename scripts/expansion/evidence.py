"""Conservative, multilingual repeated-item evidence for OPML review proposals."""

import re
from collections import Counter, defaultdict

# Terms in a line must refer to the named editorial section. Synonyms
# count once per item. A single rich story cannot establish a topic.
TERMS = {
    "Software & Computing": "Python Linux Django GitHub Docker Kubernetes JavaScript TypeScript SwiftUI React PostgreSQL Rustlang Debian Ubuntu macOS iOS API Android NixOS compiler database SQL SQLite HTML CSS Java WebAssembly Git Emacs Neovim Vim LLM Ruby Rails PHP Redis WordPress kernel programming=programação=programación=编程 software=软件 codebase frontend backend debugging=调试 cryptography encryption open-source",
    "Gadgets & Engineering": "iPhone iPad AirPods MacBook iMac Pixel Samsung Sony smartphone smartphones headphones camera=câmera=cámara DSLR mirrorless microcontroller Arduino ESP32 Raspberry",
    "Cooking & Recipes": "recipe=receita=receta=食谱 recipes=receitas=recetas baking=confeitaria cake=bolo=pastel bread=pão=pan cookies=biscoitos=galletas pudding salad=salada=ensalada chicken=frango=pollo beef=carne pasta=macarrão soup=sopa vegan=vegano chocolate dessert=sobremesa pie cheesecake pancakes muffins sauce=molho=salsa potatoes=batatas tofu pizza sourdough butter vanilla cinnamon caramel cheese=queijo=queso garlic=alho lemon=limão pastry avocado",
    "Music": "album=álbum albums=álbuns band=banda bands=bandas concert=concerto concerts=concertos guitarist guitar=guitarra vocalist drummer recordings concerts singles music=música=音乐 musician=músico musicians=músicos jazz piano violin punk metal singer=cantor songs=canções=canciones song=canção=canción symphony orchestra=orquestra opera=ópera rock",
    "Books & Literature": "books=livros=libros book=livro=libro author=autor authors=autores reading=leitura=lectura novel=romance novels poems=poemas poem=poema fiction=ficção=ficción poetry=poesia=poesía literary=literário literature=literatura novelist publisher=editora bookstore=livraria manga comics",
    "Video Games": "Xbox Nintendo PlayStation PS5 Steam Deck Switch Zelda Minecraft Pokémon RPG gameplay videogames gaming games=jogos=游戏 esports consoles game=jogo",
    "Football": "football=futebol=fútbol soccer goal=golo=gol goalkeeper striker champions UEFA FIFA Arsenal Liverpool Manchester Chelsea Tottenham Barcelona Flamengo Palmeiras Corinthians Bundesliga midfielder Brasileirão",
    "Team & Individual Sports": "NBA WNBA basketball=basquete Celtics Lakers Knicks baseball MLB Yankees Dodgers tennis=tênis=tenis ATP Wimbledon",
    "Space & Astronomy": "astronomy=astronomia=astronomía NASA planet=planeta telescope=telescópio galaxy=galáxia nebula astrophotography orbit lunar moon=lua=luna Mars Jupiter ISS SpaceX asteroid Hubble astronomers",
    "Visual Arts": "photography=fotografia=fotografía photographer=fotógrafo photographs portraits portrait painting paintings watercolor illustrations illustration sketchbook drawings sculpture gallery exhibition galleries",
    "Film & Television": "film=filme films=filmes cinema movies=películas movie=película Netflix HBO Disney actors=atores director=diretor filmmaker Oscar screenplay thriller documentary=documentário",
    "Education": "teachers=professores school=escola schools=escolas students=alunos=estudantes teacher=professor classroom=aula curriculum teaching=ensino education=educação=educación literacy pedagogy",
    "Religion": "Bible=bíblia biblical=bíblico Scripture gospel=evangelho church=igreja prayer=oração sermon=sermão Jesus Christ=Cristo Christian=cristão Catholic=católico parish saints psalm theology=teologia Quran Islam",
    "Medicine & Public Health": "medicine=medicina medical=médico cancer=câncer=cáncer treatment=tratamento=tratamiento patients=pacientes patient=paciente disease=doença diabetes vaccine=vacina vaccines=vacinas hospital hospitals healthcare=saúde clinical therapy=terapia surgery=cirurgia",
    "Travel": "travel=viagem=viaje hotels=hotéis hotel tourism=turismo vacation itinerary=roteiro flights=voos cruise destination destinations backpacking traveler tourist",
    "Cars & Motorcycles": "Tesla BMW Honda Toyota Audi Porsche Hyundai Ford Volkswagen Nissan sedan SUV motorcycle=moto cars=carros automaker EV",
    "Motor & Action Sports": "MotoGP F1 Ferrari paddock Verstappen McLaren qualifying podium motorsport NASCAR race racing",
    "Pets": "dogs=cães dog=cachorro puppies filhotes puppy canine cats=gatos cat=gato kitten veterinarian veterinary",
    "Economy & Markets": "stocks ações investing investors=investidores equities inflation=inflação=inflación GDP=PIB markets=mercados economy=economia markets earnings portfolio dividends ETF recession bonds",
    "Politics & Government": "election=eleição=elección elections=eleições=elecciones parliament=parlamento congress=congresso government=governo=gobierno senate=senado politics=política president=presidente electoral Democrats Republicans Trump Bolsonaro Lula",
    "Wildlife & Nature": "birds=pássaros birding wildlife bird species=espécies habitat conservation biodiversity migration eagle owl insects",
    "Tabletop & Puzzles": "chess=xadrez=ajedrez checkmate puzzle puzzles sudoku pawn grandmaster tabletop boardgame boardgames",
}

VOCAB = {}
for sub, terms in TERMS.items():
    for term in terms.split():
        canonical, *aliases = term.split("=")
        for alias in (canonical, *aliases):
            VOCAB[alias.casefold()] = (sub, canonical)
TOKEN = re.compile(r"[\w]+(?:-[\w]+)?")
CJK = [k for k in VOCAB if re.search("[一-鿿]", k)]


def repeated(texts):
    votes = Counter()
    tags = defaultdict(Counter)
    for text in dict.fromkeys(texts):
        text = text.casefold()
        words = set(TOKEN.findall(text))
        words.update(k for k in CJK if k in text)
        matches = {VOCAB[w] for w in words if w in VOCAB}
        for sub, term in sorted(matches):
            tags[sub][term] += 1
        votes.update(sorted({sub for sub, _ in matches}))
    if not votes:
        return None
    best, count = votes.most_common(1)[0]
    runner = votes.most_common(2)[1][1] if len(votes) > 1 else 0
    signals = tags[best].most_common(5)
    if (
        count < max(4, len(texts) * 0.4)
        or count < runner * 2
        or len(signals) < 3
        or signals[1][1] < 2
    ):
        return None
    return best, [term for term, n in signals], count


def evidence(items):
    titles = [i[0] for i in items]
    short = repeated(titles)
    combined = repeated([x[0] + " " + x[3][:230] for x in items])
    if short and combined and short[0] != combined[0]:
        return None
    if not combined:
        return None
    if not short and combined[2] < max(5, 0.6 * len(items)):
        return None
    return combined


def evaluate(db, folder, batch):
    import json

    from scripts.expansion.review import save

    rows = []
    for i, result in db.execute(
        """select id,result from queue join attempts using(id) where batch=?
       and attempts.rowid=(select max(rowid) from attempts a where a.id=queue.id) order by id""",
        (batch,),
    ):
        a = json.loads(result)
        if "error" in a:
            continue
        proposal = evidence(a["items"])
        if proposal:
            sub, tags, n = proposal
            rows.append(dict(input_id=i, subcategory=sub, tags=", ".join(tags), hits=n))
    if rows:
        save(folder / (batch + "-evidence.csv"), rows)


if __name__ == "__main__":
    import argparse
    import sqlite3
    from pathlib import Path

    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    folder = args.directory / "screened"
    db = sqlite3.connect(args.directory / "queue.sqlite", timeout=30)
    for path in sorted(folder.glob("*.parquet")):
        if args.refresh or not (folder / (path.stem + "-evidence.csv")).exists():
            evaluate(db, folder, path.stem)
            print(path.stem, flush=True)
