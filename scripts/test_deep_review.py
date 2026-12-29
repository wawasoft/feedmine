from scripts.expansion.deep import needs_more,expanded,distinct

def test_more():
    item=['a','https://example.org/1','', 'x'*400]
    assert not needs_more([item])
    assert needs_more([item]*3)
    assert len(distinct([item,item]))==1

def test_long():
    data=b'<rss><channel><item><description>Short</description><encoded>'+b'x'*6000+b'</encoded></item></channel></rss>'
    assert len(expanded(data)['items'][0][3])==1600

def test_consensus():
    from scripts.expansion.reading import consensus
    assert not consensus(['a','a','a','b'],4)
    assert not consensus(['a']*4+['b']*3,7)
    assert consensus(['a']*5+['b']*2,7)==('a',5)
    assert not consensus(['a']*4,12)

def test_language():
    from scripts.expansion.checks import language
    assert language('')=='und'
    assert language('Este projeto organiza notícias de diferentes lugares do mundo para os leitores brasileiros. '*5)=='pt'

def test_evidence():
    from scripts.expansion.checks import Signals
    s=Signals([])
    assert not s.vote(['Python Linux Docker']*8)
    assert not s.vote(['Python Linux Docker','personal','news','games','culture'])
    assert s.vote(['Python Linux Docker '+str(i) for i in range(8)])[0]=='Software & Computing'
    assert not s.vote(['Python Python Python '+str(i) for i in range(8)])

def test_choose():
    from scripts.expansion.combine import choose
    row={'language':'en'}
    screen={'state':'topic','media':'text','subcategory':'Music'}
    vote={'topic':'Music'}
    check={'term_topic':'Music','risk':'','language':'en','tags':'jazz, piano, vinyl, https','term_hits':'6'}
    assert choose(row,screen,vote,check)=={'subcategory':'Music','tags':'jazz, piano, vinyl','hits':6}
    assert choose(row,{**screen,'state':'policy+topic'},vote,check) is None
    assert choose(row,{**screen,'media':'audio'},vote,check) is None
    assert choose(row,{**screen,'subcategory':'Film & Television'},vote,check) is None
    assert choose(row,screen,{'topic':'Film & Television'},check) is None
    assert choose(row,screen,vote,{**check,'risk':'policy'}) is None
    assert choose(row,screen,vote,{**check,'language':'de'}) is None
    assert choose({**row,'language':'de'},screen,vote,check) is None
    assert choose(row,screen,vote,{**check,'tags':'jazz, piano, https'}) is None
