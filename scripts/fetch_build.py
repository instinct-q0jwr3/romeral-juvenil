#!/usr/bin/env python3
"""Fetch RFAF pnfg data for C.D. Futbol Romeral (3a Andaluza Juvenil Malaga G1) and build a static site in docs/."""
from __future__ import annotations
import html,json,re,subprocess,sys,datetime
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT=Path(__file__).resolve().parents[1]; RAW=ROOT/'raw'; OUT=ROOT/'docs'; ESC=OUT/'escudos'
TEAM='C.D. FUTBOL ROMERAL'
TEAM_SHORT='ROMERAL'
NJ=30
U_CLAS='https://www.rfaf.es/pnfg/NPcd/NFG_VisClasificacion?cod_primaria=1000120&codgrupo=48465932&codcompeticion=48465931'
U_CAL='https://www.rfaf.es/pnfg/NPcd/NFG_VisCalendario_Vis?cod_primaria=1000120&codtemporada=22&codcompeticion=48465931&codgrupo=48465932&CodJornada=1'
U_CMP='https://www.rfaf.es/pnfg/NPcd/NFG_CmpJornada?cod_primaria=1000120&CodTemporada=22&CodGrupo=48465932&CodCompeticion=48465931&CodJornada={}'
D_DEFAULT=[2,5,9,4,1,0,8,6,3,7,1,3,5,7,9,0,2,4,6,8,0,2,4,6,8,1,3,5,7,9,7,5,2,0,9,6,3,8,4,1]

def fetch(name,url,minlen=5000,attempts=4):
    import time,os
    jar=RAW/'cookies.txt'
    p=RAW/f'{name}.html'; tmp=RAW/f'{name}.tmp'
    if os.environ.get('RFAF_CACHE_ONLY') and p.exists() and p.stat().st_size>minlen:
        print(f'NOTE fetch {name}: cache-only mode')
        return p.read_text(encoding='latin-1',errors='replace')
    for attempt in range(attempts):
        if attempt: time.sleep(8*attempt)
        subprocess.run(['curl','-sL','--max-time','40','-b',str(jar),'-c',str(jar),url,'-o',str(tmp)],check=False)
        t=tmp.read_text(encoding='latin-1',errors='replace') if tmp.exists() else ''
        if len(t)>minlen and 'No se ha aceptado el cookie' not in t:
            tmp.replace(p)
            time.sleep(5)
            return t
    tmp.unlink(missing_ok=True)
    if p.exists() and p.stat().st_size>minlen:
        print(f'WARN fetch {name}: using stale cache')
        return p.read_text(encoding='latin-1',errors='replace')
    raise SystemExit(f'fetch failed for {name}')

def clean(s):
    s=re.sub(r'<[^>]+>','',s)
    s=html.unescape(s).replace('\xa0',' ')
    return re.sub(r'\s+',' ',s).strip()

def darray(h):
    m=re.search(r'g d=\[([0-9,]+)\]',h)
    if m:
        arr=[int(x) for x in m.group(1).split(',')]
        if len(arr)>=40: return arr
    return D_DEFAULT

def decode_score(region,d):
    """Return (gl, gv) as strings, or None if not played.
    Digits live in <i class=fa-solid> slots in document order; each slot carries
    its digit via ntype JS, a CSS content rule, or literal text. Never sort by
    character position across mechanisms: the eval/script blobs inflate offsets
    and flip the order (bug 27/09: Churriana 5-0 salia 0-5)."""
    slots=[m.start() for m in re.finditer(r'<i class=fa-solid>',region)]
    digs=[]
    for k,st in enumerate(slots):
        en=slots[k+1] if k+1<len(slots) else len(region)
        chunk=region[st:en]
        nts=re.findall(r'ntype\("idh\d+",(\d+),(\d+),',chunk)
        if nts:
            digs.extend(str(d[int(i)*10+int(n)]) for n,i in nts); continue
        css=list(re.finditer(r'#idh(\d+):(before|after)\{content:"(\\[0-9a-fA-F]{4}|\d)"(;display:none)?\}',chunk))
        if css:
            for m in css:
                if m.group(4):  # css decoy hidden -> literal text is real
                    mm=re.search(r'<span id=idh'+m.group(1)+r'>\s*([^<])',chunk)
                    if mm: digs.append(mm.group(1))
                else:
                    v=m.group(3)
                    digs.append(chr(int(v[1:],16)) if v.startswith('\\') else v)
            if digs: continue
        t=re.sub(r'<script>.*?</script>','',chunk,flags=re.S)
        t=re.sub(r'<style>.*?</style>','',t,flags=re.S)
        t=re.sub(r'<span style="display:none;">.*?</span>','',t,flags=re.S)
        digs.extend(re.findall(r'(\d)',re.sub(r'<[^>]+>','',t)))
    if len(digs)>=2: return digs[0],digs[1]
    return None

def parse_clasificacion(h):
    rows=re.findall(r'<tr[^>]*>(.*?)</tr>',h,re.S)
    table=[]
    for r in rows:
        cells=[clean(c) for c in re.findall(r'<td[^>]*>(.*?)</td>',r,re.S)]
        if len(cells)>=12 and cells[1].isdigit():
            def n(i):
                try: return int(cells[i])
                except Exception: return 0
            mc=re.search(r'[Cc]odigo_[Ee]quipo=(\d+)',r) or re.search(r'codequipo=(\d+)',r)
            table.append({'pos':int(cells[1]),'equipo':cells[2],'code':mc.group(1) if mc else '',
                          'pts':cells[3],
                          'j':n(4)+n(8),'g':n(5)+n(9),'e':n(6)+n(10),'p':n(7)+n(11),
                          'gf':cells[12],'gc':cells[13] if len(cells)>13 else '',
                          'romeral':TEAM_SHORT in cells[2].upper()})
    return table

def parse_jornada(h,d):
    """Parse a NFG_CmpJornada page -> list of match dicts."""
    blocks=re.split(r'<tr><td>\s*<table width="100%">',h)
    matches=[]
    for b in blocks[1:]:
        ml=re.search(r'escudo_widgetL>\s*<img src="([^"]+)"',b)
        nl=re.search(r'font_widgetL.*?Codigo_Equipo=(\d+)">\s*(.*?)\s*</a>',b,re.S)
        mv=re.search(r'font_widgetV.*?Codigo_Equipo=(\d+)">\s*(.*?)\s*</a>',b,re.S)
        vv=re.search(r'escudo_widgetV>\s*<img src="([^"]+)"',b)
        if not (nl and mv): continue
        ma=re.search(r'NFG_CmpPartido\?cod_primaria=1000120&CodActa=(\d+)',b)
        ms=re.search(r'<h4><strong>(.*?)</strong>\s*</h4>',b,re.S)
        score=decode_score(ms.group(1),d) if ms else None
        hors=[clean(x) for x in re.findall(r'class=horario[^>]*>(.*?)</span>',b,re.S)]
        hors=[x for x in hors if x]
        fecha=hors[0] if hors else ''
        hora=hors[1] if len(hors)>1 else ''
        romeral=TEAM_SHORT in (nl.group(2)+mv.group(2)).upper()
        venue_link=re.search(r'<a\b[^>]*NFG_VisCampos\?[^>]*>(.*?)</a>',b,re.S|re.I) if romeral and hora and not score else None
        venue={'campo':clean(venue_link.group(1))} if venue_link else {}
        matches.append({'local':clean(nl.group(2)),'local_code':nl.group(1),
                        'visitante':clean(mv.group(2)),'visitante_code':mv.group(1),
                        'escudo_l':ml.group(1) if ml else '','escudo_v':vv.group(1) if vv else '',
                        'gl':score[0] if score else '','gv':score[1] if score else '',
                        'fecha':fecha,'hora':hora,'acta':ma.group(1) if ma else '',
                        'romeral':romeral,**venue})
    return matches

def norm(s):
    return re.sub(r'\s+',' ',s.upper()).strip()

def parse_jornada_cal(h,j,d):
    """Fallback: jornada J section from the full VisCalendario page."""
    i=h.find(f'fecha_jornada_org_{j}>')
    if i<0: return []
    k=h.find(f'fecha_jornada_org_{j+1}>',i) if j<30 else len(h)
    if k<0: k=len(h)
    seg=h[i:k]
    ms=[]
    for r in re.findall(r'<tr>\s*<td width="47%" align=right>(.*?)</tr>',seg,re.S):
        cells=re.findall(r'<td[^>]*>(.*?)</td>','<td width="47%" align=right>'+r,re.S)
        if len(cells)<3: continue
        local,visit=clean(cells[0]),clean(cells[2])
        sc=decode_score(cells[1],d)
        ms.append({'local':local,'local_code':'','visitante':visit,'visitante_code':'',
                   'escudo_l':'','escudo_v':'',
                   'gl':sc[0] if sc else '','gv':sc[1] if sc else '',
                   'fecha':'','hora':'','acta':'','romeral':TEAM_SHORT in (local+visit).upper()})
    return ms

def short_name(n):
    n=n.strip().title()
    if ',' in n:
        sur,fst=n.split(',',1)
        fst=fst.strip()
        return f"{sur.strip().title()}, {fst[0]}." if fst else sur.strip().title()
    return n


def parse_lineup_rows(seg):
    """Titulares/Suplentes section of an acta -> [{'id','dorsal','name','full','noshow'}]"""
    out=[]
    for m in re.finditer(r"<tr onclick=\"location\.href='NFG_EstadisticasJugador\?[^']*jugador=(\d+)[^']*'[^>]*>(.*?)</tr>",seg,re.S):
        jid,row=m.group(1),m.group(2)
        cells=[re.sub(r'\s+',' ',re.sub(r'<[^>]+>','',td)).strip() for td in re.findall(r'<td[^>]*>(.*?)</td>',row,re.S)]
        cells=[c for c in cells if c]
        name=next((c for c in cells if not c.isdigit() and len(c)>2),'')
        dorsal=next((c for c in cells if c.isdigit()),'')
        out.append({'id':jid,'dorsal':dorsal,'name':short_name(name),'full':name.strip().title(),'noshow':'icon_no_presentado' in row})
    return out

def parse_acta(h,d):
    """Parse a NFG_CmpPartido acta -> {'goals':[...], 'cards':[...]}"""
    out={'goals':[],'cards':[]}
    ig=h.find('Goles</div>')
    teams=[(m.start(),clean(m.group(1))) for m in re.finditer(r'class=number[^>]*>([^<]{3,60})</div>',h)
           if 'rbitro' not in m.group(1) and m.group(1).strip()!='Goles']
    if ig>0:
        end=teams[0][0] if teams else ig+20000
        seg=h[ig:end]
        prev=[0,0]
        for tr in re.findall(r'<tr>(.*?)</tr>',seg,re.S):
            mk=re.search(r'title="([^"]*)"',tr)
            kind={'Gol normal':'','Gol de penalti':' (p.)','Gol en propia puerta':' (pp)'}.get(mk.group(1),'') if mk else ''
            sc=decode_score(tr,d)
            mm=re.search(r"\((\d+)'\)",tr)
            tds=re.findall(r'<td[^>]*>(.*?)</td>',tr,re.S)
            name=short_name(clean(tds[-1])) if tds else ''
            name=re.sub(r"^\(\d+'\)\s*",'',name)
            if sc and mm and name:
                gl,gv=int(sc[0]),int(sc[1])
                side='l' if gl>prev[0] else 'v'
                prev=[gl,gv]
                out['goals'].append({'side':side,'min':mm.group(1),'name':name,'kind':kind})
    out['lineups']={}
    for ti,(pos,tname) in enumerate(teams[:2]):
        seg=h[pos:teams[ti+1][0] if ti+1<len(teams) else len(h)]
        p_tit=seg.find('>Titulares<'); p_sup=seg.find('>Suplentes<'); p_tar=seg.find('>Tarjetas<')
        if p_tit>=0 and p_sup>p_tit:
            side='l' if ti==0 else 'v'
            end_sup=p_tar if p_tar>p_sup else len(seg)
            out['lineups'][side]={'tit':parse_lineup_rows(seg[p_tit:p_sup]),'sup':parse_lineup_rows(seg[p_sup:end_sup])}
        for tr in re.findall(r'<tr>(.*?)</tr>',seg,re.S):
            if 'tarj_' not in tr: continue
            mc=re.search(r'tarj_([a-z_]+)\.gif',tr)
            mm=re.search(r"\((\d+)'\)",tr)
            tds=re.findall(r'<td[^>]*>(.*?)</td>',tr,re.S)
            name=short_name(clean(tds[-1])) if tds else ''
            name=re.sub(r"^\(\d+'\)\s*",'',name)
            kind='roja' if mc and 'roja' in mc.group(1) else 'amarilla'
            if mm and name:
                out['cards'].append({'team':norm(tname),'min':mm.group(1),'name':name,'kind':kind})
    return out

def dl_crest(url,code):
    if not url or not code: return ''
    ext=url.rsplit('.',1)[-1].lower()
    if ext not in ('png','jpg','jpeg','gif','svg','webp'): ext='png'
    fn=f'escudos/{code}.{ext}'
    p=OUT/fn
    if p.exists() and p.stat().st_size>100: return fn
    r=subprocess.run(['curl','-sL','--max-time','30',url,'-o',str(p)],check=False)
    if r.returncode!=0 or not p.exists() or p.stat().st_size<100:
        p.unlink(missing_ok=True); return ''
    head=p.read_bytes()[:16]
    if head.strip().startswith(b'<'):  # html error page
        p.unlink(missing_ok=True); return ''
    return fn

def crest_img(fn,alt=''):
    if fn: return f'<img class="esc" src="{fn}" alt="" loading="lazy">'
    return '<img class="esc" src="escudos/placeholder.svg" alt="" loading="lazy">'


def jornada_actual_semana(fechas_org,now):
    """Jornada vigente: la primera cuyo domingo (semana lunes-domingo de su fecha oficial) aun no ha pasado."""
    today=now.date()
    for j in range(1,NJ+1):
        f=fechas_org.get(j)
        if not f: continue
        try: d=datetime.datetime.strptime(f,'%d-%m-%Y').date()
        except Exception: continue
        sunday=d-datetime.timedelta(days=d.weekday())+datetime.timedelta(days=6)
        if sunday>=today: return j
    return NJ

def main():
    horarios_only='--horarios' in sys.argv
    RAW.mkdir(exist_ok=True); OUT.mkdir(exist_ok=True); ESC.mkdir(exist_ok=True)
    now=datetime.datetime.now(ZoneInfo('Europe/Madrid'))
    stamp=now.strftime('%d/%m/%Y, %H:%M')+' CEST' if now.dst() else now.strftime('%d/%m/%Y, %H:%M')+' CET'

    cached_clas=RAW/'clasificacion.html'
    if horarios_only and cached_clas.exists():
        h_clas=cached_clas.read_text(encoding='latin-1',errors='replace')
    else:
        h_clas=fetch('clasificacion',U_CLAS)
    tabla=parse_clasificacion(h_clas)

    h_cal=fetch('calendario_full',U_CAL)
    fechas_org={int(m.group(1)):m.group(2) for m in re.finditer(r'fecha_jornada_org_(\d+)>\((\d{2}-\d{2}-\d{4})\)',h_cal)}

    prev={}
    try: prev=json.loads((RAW/'data.json').read_text(encoding='utf-8'))
    except Exception: pass
    ultima_prev=int(prev.get('ultima_jugada') or 0)
    jornadas={}
    crests={}
    d_cal=darray(h_cal)
    name2code={}
    for j in range(1,NJ+1):
        ms=[]
        cached=RAW/f'cmp_j{j}.html'
        ct=cached.read_text(encoding='latin-1',errors='replace') if cached.exists() else ''
        in_window=abs(j-ultima_prev)<=1 or j==ultima_prev+2
        if len(ct)>20000 and not in_window:
            ms=parse_jornada(ct,darray(ct))
        if not ms:
            try:
                h=fetch(f'cmp_j{j}',U_CMP.format(j),minlen=20000,attempts=2)
                ms=parse_jornada(h,darray(h))
            except SystemExit:
                ms=[]
        if not ms:
            ms=parse_jornada_cal(h_cal,j,d_cal)
            for m in ms:
                m['local_code']=name2code.get(norm(m['local']),'')
                m['visitante_code']=name2code.get(norm(m['visitante']),'')
        else:
            for m in ms:
                name2code.setdefault(norm(m['local']),m['local_code'])
                name2code.setdefault(norm(m['visitante']),m['visitante_code'])
        jornadas[j]=ms
        for m in ms:
            for code,url in ((m['local_code'],m['escudo_l']),(m['visitante_code'],m['escudo_v'])):
                if code and url and code not in crests: crests[code]=url
    escudo_file={code:dl_crest(url,code) for code,url in crests.items()}

    # Guard (29/11/2026): a 0-0 in the listing without an acta is the in-progress placeholder, not a ficha/acta score. Keep it pending.
    for j in jornadas:
        for m in jornadas[j]:
            if m['gl']=='0' and m['gv']=='0' and not m.get('acta',''): m['gl']=m['gv']=''
    actas={}
    for j in jornadas:
        for m in jornadas[j]:
            aid=m.get('acta','')
            if not aid or m['gl']=='': continue
            ap=RAW/f'acta_{aid}.html'
            h=ap.read_text(encoding='latin-1',errors='replace') if ap.exists() else ''
            if len(h)<50000:
                if horarios_only: continue
                try: h=fetch(f'acta_{aid}','https://www.rfaf.es/pnfg/NPcd/NFG_CmpPartido?cod_primaria=1000120&CodActa=%s&cod_acta=%s'%(aid,aid),minlen=50000,attempts=2)
                except SystemExit: continue
            actas[aid]=parse_acta(h,darray(h))
    data_actas=actas

    jugadas=[j for j in jornadas if any(m['gl']!='' for m in jornadas[j])]
    ultima=max(jugadas) if jugadas else 0
    actual=jornada_actual_semana(fechas_org,now)
    jugados=sum(1 for j in jornadas for m in jornadas[j] if m['gl']!='')
    total=sum(len(v) for v in jornadas.values())

    data={'actualizado':stamp,'clasificacion':tabla,
          'jornadas':{str(j):jornadas[j] for j in jornadas},'fechas_org':fechas_org,
          'ultima_jugada':ultima,'jornada_actual':actual,
          'actas':{k:v for k,v in data_actas.items()}}
    (RAW/'data.json').write_text(json.dumps(data,ensure_ascii=False,indent=1),encoding='utf-8')

    render(tabla,jornadas,fechas_org,ultima,actual,escudo_file,stamp,actas)
    print(f"Built site{'(horarios)' if horarios_only else ''}: {len(tabla)} equipos, {total} partidos ({jugados} jugados), jornada actual {actual}, escudos {sum(1 for v in escudo_file.values() if v)}/{len(crests)}, actualizado {stamp}")

NAV=[('jornadas.html','Jornadas'),('plantilla.html','Plantilla')]
def page(title,active,body):
    nav=''.join(f'<a href="{u}" class="{"on" if u==active else ""}">{t}</a>' for u,t in NAV)
    return f'''<!DOCTYPE html>
<html lang="es"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Liga 26/27</title>
<link rel="stylesheet" href="style.css?v={int(datetime.datetime.now().timestamp())}">
</head><body>
<header><div class="wrap nav"><a class="brand" href="index.html">Liga 26/27</a><nav>{nav}</nav></div></header>
<main class="wrap">
{body}
</main>
<footer><div class="wrap">Datos: Real Federación Andaluza de Fútbol (rfaf.es) · 3ª Andaluza Juvenil Málaga · Grupo 1</div></footer>
<script>
document.querySelectorAll('details.mwrap').forEach(function(d){{
 d.addEventListener('toggle',function(){{
  if(d.open){{document.querySelectorAll('details.mwrap[open]').forEach(function(o){{if(o!==d)o.open=false;}});}}
 }});
}});
</script>
</body></html>'''

def fdate(dd):
    if not dd: return ''
    try:
        d=datetime.datetime.strptime(dd,'%d-%m-%Y')
        return d.strftime('%d/%m/%Y')
    except Exception: return dd

DIAS=['lunes','martes','miércoles','jueves','viernes','sábado','domingo']
def fdate_sem(dd):
    if not dd: return ''
    try:
        d=datetime.datetime.strptime(dd,'%d-%m-%Y')
        return DIAS[d.weekday()]+' '+d.strftime('%d/%m/%Y')
    except Exception: return dd

def jornada_title(j,fecha,ms):
    # La fecha de la federación identifica la jornada, no el único día de juego.
    scheduled=sorted({datetime.datetime.strptime(m['fecha'],'%d-%m-%Y').date() for m in ms
                      if m.get('hora') and re.fullmatch(r'\d{2}-\d{2}-\d{4}',m.get('fecha',''))})
    if len(scheduled)>1 and all(not m['gl'] for m in ms):
        first,last=scheduled[0],scheduled[-1]
        start=first.strftime('%d') if (first.year,first.month)==(last.year,last.month) else first.strftime('%d/%m/%Y')
        return f'Jornada {j} · {start}–{last:%d/%m/%Y}'
    return f'Jornada {j}'+(f' · {fdate(fecha)}' if fecha else '')

def venue_html(m):
    campo=m.get('campo','')
    return f'<span class="venue">{html.escape(campo)}</span>' if campo else ''

def fmt_ev(a,m):
    nl,nv=norm(m['local']),norm(m['visitante'])
    ev_l,ev_v=[],[]
    for g in a.get('goals',[]):
        t=f"\u26bd {g['min']}' {html.escape(g['name'])}{g['kind']}"
        (ev_l if g['side']=='l' else ev_v).append(t)
    for c in a.get('cards',[]):
        ico='\U0001f7e5' if c['kind']=='roja' else '\U0001f7e8'
        t=f"{ico} {c['min']}' {html.escape(c['name'])}"
        if c['team']==nl: ev_l.append(t)
        elif c['team']==nv: ev_v.append(t)
        else: (ev_l if len(ev_l)<=len(ev_v) else ev_v).append(t)
    return ev_l,ev_v

def match_row(m,escudo_file,actas):
    rm=' rm' if m['romeral'] else ''
    el=crest_img(escudo_file.get(m['local_code'],''))
    ev=crest_img(escudo_file.get(m['visitante_code'],''))
    if m['gl']!='':
        mid=f'<span class="sc">{m["gl"]} - {m["gv"]}</span>'
    else:
        hora=m['hora'] if m['hora'] else 'hora por confirmar'
        mid=f'<span class="hr"><span class="hrd">{fdate(m["fecha"])}</span><span class="hrh">{hora}</span></span>'
    sub=''
    if m['gl']!='' and m['fecha']:
        sub=f'<div class="sub">{fdate(m["fecha"])}</div>'
    head=f'''<div class="mt home">{el}<span>{html.escape(m["local"])}</span></div>
<div class="mm">{mid}{sub}</div>
<div class="mt away">{ev}<span>{html.escape(m["visitante"])}</span></div>'''
    a=actas.get(m.get('acta','')) if m.get('acta') else None
    det=''
    if a and m['gl']!='':
        ev_l,ev_v=fmt_ev(a,m)
        evhtml=''
        if ev_l or ev_v:
            evhtml=('<div class="det"><div>'+'<br>'.join(ev_l)+'</div><div>'+'<br>'.join(ev_v)+'</div></div>')
        lu=a.get('lineups') or {}
        if evhtml and lu.get('l') and lu.get('v'):
            aid=m.get('acta','') or 'x%d'%(abs(hash(m['local']+m['visitante']))%99999)
            def xicol(side):
                d=lu[side]
                tit=''.join('<div><span class="d">%s</span>%s%s</div>'%(
                    p['dorsal'],html.escape(p['name']),'<span class="np" title="No presentado">np</span>' if p['noshow'] else '') for p in d['tit'])
                sup=' &middot; '.join('%s %s'%(p['dorsal'],html.escape(p['name'])) for p in d['sup'])
                suphtml='<div class="xib"><b>SUPLENTES &middot;</b> %s</div>'%sup if sup else ''
                return '<div><div class="xi">%s</div>%s</div>'%(tit,suphtml)
            cols=xicol('l')+xicol('v')
            det=('''<div class="dett">
<input class="tabr tabr-p" type="radio" name="tb-%s" id="tb-%s-p" checked>
<input class="tabr tabr-a" type="radio" name="tb-%s" id="tb-%s-a">
<div class="tabbar"><label class="lb-p" for="tb-%s-p">Partido</label><label class="lb-a" for="tb-%s-a">Alineaciones</label></div>
<div class="pane pane-p">%s</div>
<div class="pane pane-a"><div class="xi2">%s</div></div>
</div>'''%(aid,aid,aid,aid,aid,aid,evhtml,cols))
        else:
            det=evhtml
    if det:
        return f'''<details class="mwrap{rm}" name="jdet"><summary class="mrow"><span class="chev">&#9662;</span>{head}</summary>{det}</details>'''
    return f'''<div class="mwrap{rm}"><div class="mrow">{head}</div>{venue_html(m)}</div>'''

def tabla_html(tabla,escudo_file):
    rows=''
    for t in tabla:
        cls=' class="rm"' if t['romeral'] else ''
        rows+=f'<tr{cls}><td class="pos">{t["pos"]}</td><td class="eq">{crest_img(escudo_file.get(t["code"],""))}<span>{html.escape(t["equipo"])}</span></td><td class="num pts">{t["pts"]}</td><td class="num">{t["j"]}</td><td class="num">{t["g"]}</td><td class="num">{t["e"]}</td><td class="num">{t["p"]}</td><td class="num">{t["gf"]}</td><td class="num">{t["gc"]}</td></tr>\n'
    return '<table class="tabla"><thead><tr><th>#</th><th>Equipo</th><th>Pts</th><th>J</th><th>G</th><th>E</th><th>P</th><th>GF</th><th>GC</th></tr></thead>\n<tbody>'+rows+'</tbody></table>'


def plantilla_rows(jornadas,actas):
    """Season aggregates for Romeral players, computed from actas."""
    players={}
    def ent(key,name,dorsal):
        e=players.setdefault(key,{'name':name,'dorsal':dorsal,'conv':0,'tit':0,'g':0,'ta':0,'tr':0})
        if dorsal: e['dorsal']=dorsal
        if len(name)>len(e['name']): e['name']=name
        return e
    for j in jornadas:
        for m in jornadas[j]:
            if not m.get('romeral') or m['gl']=='': continue
            a=actas.get(m.get('acta',''))
            if not a: continue
            rom_local=TEAM_SHORT in m['local'].upper()
            side='l' if rom_local else 'v'
            rname=norm(m['local'] if rom_local else m['visitante'])
            lu=(a.get('lineups') or {}).get(side)
            if not lu: continue
            id2key={}
            for lst,istit in ((lu['tit'],True),(lu['sup'],False)):
                for p in lst:
                    k=p['id'] or ('nm:'+norm(p['name']))
                    e=ent(k,p['full'],p['dorsal'])
                    e['conv']+=1
                    if istit and not p['noshow']: e['tit']+=1
                    id2key[norm(p['name'])]=k
            def evkey(nm):
                return id2key.get(norm(nm),'nm:'+norm(nm))
            for g in a.get('goals',[]):
                if g['side']==side: ent(evkey(g['name']),g['name'],'')['g']+=1
            for c in a.get('cards',[]):
                if c['team']==rname:
                    ent(evkey(c['name']),c['name'],'')['ta' if c['kind']=='amarilla' else 'tr']+=1
    return sorted(players.values(),key=lambda e:(-e['g'],-e['conv'],-e['tit'],e['name']))

def render(tabla,jornadas,fechas_org,ultima,actual,escudo_file,stamp,actas):
    # --- index
    rom=next((t for t in tabla if t['romeral']),None)
    rm_next=None; rm_last=None
    for j in sorted(jornadas):
        for m in jornadas[j]:
            if not m['romeral']: continue
            if m['gl']!='' : rm_last=(j,m)
            elif rm_next is None: rm_next=(j,m)
    stats=''
    if rom:
        stats=f'<div class="stats"><span><b>{rom["pos"]}º</b> clasificado</span><span><b>{rom["pts"]}</b> puntos</span><span><b>{rom["gf"]}-{rom["gc"]}</b> goles</span><span><b>{rom["j"]}</b> jugados</span></div>'
    blocks=''
    if rm_next:
        j,m=rm_next
        hora=m['hora'] if m['hora'] else 'hora por confirmar'
        blocks+=f'''<h3 class="lbl">Próximo partido</h3>
<a class="bigrow rm" href="jornada-{j}.html"><span class="tag">J{j} · {fdate_sem(m["fecha"])} · {hora}</span>
<span class="bigt">{html.escape(m["local"])} vs {html.escape(m["visitante"])}</span>{venue_html(m)}</a>'''
    if rm_last:
        j,m=rm_last
        est='G' if False else ''
        blocks+=f'''<h3 class="lbl">Último resultado</h3>
<a class="bigrow" href="jornada-{j}.html"><span class="tag">J{j} · {fdate_sem(m["fecha"])}</span>
<span class="bigt">{html.escape(m["local"])} {m["gl"]} - {m["gv"]} {html.escape(m["visitante"])}</span></a>'''
    home=f'''<div class="kicker">3ª ANDALUZA JUVENIL MÁLAGA · GRUPO 1</div>
<h1>C.D. Romeral · <b>Liga 26/27</b></h1>
<p class="lede">Clasificación, resultados y jornadas del grupo.</p>
<p class="upd">Actualizado: {stamp}</p>
{stats}
{blocks}
<h3 class="lbl" id="clasificacion">Clasificación</h3>
{tabla_html(tabla,escudo_file)}
<p class="src">Fuente: <a href="https://www.rfaf.es/pnfg/NPcd/NFG_VisClasificacion?cod_primaria=1000120&amp;codgrupo=48465932&amp;codcompeticion=48465931">rfaf.es</a></p>'''
    (OUT/'index.html').write_text(page('Inicio','index.html',home),encoding='utf-8')

    # --- clasificacion (pagina retirada 27/09: redundante con la portada)
    (OUT/'clasificacion.html').write_text('<!DOCTYPE html>\n<html lang="es"><head><meta charset="utf-8"><meta http-equiv="refresh" content="0; url=index.html#clasificacion"><link rel="canonical" href="index.html#clasificacion"><title>Clasificaci\u00f3n \u00b7 Liga 26/27</title></head><body><p>La clasificaci\u00f3n ahora est\u00e1 en la <a href="index.html#clasificacion">portada</a>.</p></body></html>',encoding='utf-8')
    for j in range(1,NJ+1):
        ms=jornadas.get(j,[])
        fo=fechas_org.get(j,'')
        prevl=f'<a class="pj" href="jornada-{j-1}.html">‹ J{j-1}</a>' if j>1 else '<span class="pj off"></span>'
        nextl=f'<a class="pj" href="jornada-{j+1}.html">J{j+1} ›</a>' if j<NJ else '<span class="pj off"></span>'
        rows='\n'.join(match_row(m,escudo_file,actas) for m in ms)
        body=f'''<div class="jnav">{prevl}<span class="jt">{jornada_title(j,fo,ms)}</span>{nextl}</div>
{rows}
<p class="upd">Actualizado: {stamp}</p>'''
        (OUT/f'jornada-{j}.html').write_text(page(f'Jornada {j}','jornadas.html',body),encoding='utf-8')
    # --- plantilla
    pr=plantilla_rows(jornadas,actas)
    prows=''.join('<tr><td class="num dor">%s</td><td class="eq"><span>%s</span></td><td class="num">%d</td><td class="num">%d</td><td class="num">%d</td><td class="num">%d</td><td class="num">%d</td></tr>\n'%(
        p['dorsal'],html.escape(p['name']),p['g'],p['conv'],p['tit'],p['ta'],p['tr']) for p in pr)
    pbody='''<div class="kicker">C.D. FUTBOL ROMERAL</div>
<h1>Plantilla</h1>
<p class="lede">Acumulado de la temporada por jugador, computado de las actas de la RFAF.</p>
<table class="tabla plantilla"><thead><tr><th>Dor.</th><th>Jugador</th><th>Goles</th><th>Conv.</th><th>Tit.</th><th>TA</th><th>TR</th></tr></thead>
<tbody>%s</tbody></table>
<p class="src">Conv. = convocatorias (titular o suplente en el acta) &middot; Tit. = titularidades &middot; TA/TR = tarjetas amarillas/rojas. A este nivel la RFAF no registra las sustituciones, as&iacute; que no se puede saber qu&eacute; suplentes llegaron a jugar.</p>
<p class="upd">Actualizado: %s</p>'''%(prows,stamp)
    (OUT/'plantilla.html').write_text(page('Plantilla','plantilla.html',pbody),encoding='utf-8')

    # calendario.html = jornada actual
    ms=jornadas.get(actual,[])
    fo=fechas_org.get(actual,'')
    prevl=f'<a class="pj" href="jornada-{actual-1}.html">‹ J{actual-1}</a>' if actual>1 else '<span class="pj off"></span>'
    nextl=f'<a class="pj" href="jornada-{actual+1}.html">J{actual+1} ›</a>' if actual<NJ else '<span class="pj off"></span>'
    rows='\n'.join(match_row(m,escudo_file,actas) for m in ms)
    body=f'''<div class="kicker">JORNADAS</div>
<div class="jnav">{prevl}<span class="jt">{jornada_title(actual,fo,ms)}</span>{nextl}</div>
{rows}
<p class="upd">Actualizado: {stamp}</p>'''
    (OUT/'jornadas.html').write_text(page('Jornadas','jornadas.html',body),encoding='utf-8')
    (OUT/'calendario.html').write_text('<!DOCTYPE html>\n<html lang="es"><head><meta charset="utf-8"><meta http-equiv="refresh" content="0; url=jornadas.html"><link rel="canonical" href="jornadas.html"><title>Jornadas \u00b7 Liga 26/27</title></head><body><p>Esta p\u00e1gina se ha movido: <a href="jornadas.html">Jornadas</a>.</p></body></html>',encoding='utf-8')

if __name__=='__main__':
    main()
