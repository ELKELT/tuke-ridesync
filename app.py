import os, sqlite3, secrets, statistics
from datetime import date, datetime, timedelta
from urllib.parse import quote_plus
from flask import Flask, request, session, redirect, render_template_string, abort, flash, Response
from werkzeug.security import generate_password_hash, check_password_hash

# TUKE RideSync – MVP v3 (HIP 2026/27)
# Zmeny oproti v2 vychádzajú zo spätnej väzby testerov (formulár 11. 11. 2026) – pozri CHANGELOG v README.md.

app=Flask(__name__)
app.secret_key=os.environ.get('SECRET_KEY') or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True,SESSION_COOKIE_SAMESITE='Lax',SESSION_COOKIE_SECURE=os.environ.get('HTTPS')=='1')
DB=os.environ.get('DATABASE_PATH','ridesync.db')
REQUIRE_TUKE=os.environ.get('REQUIRE_TUKE_EMAIL','0')=='1'
TUKE_DOMAINS=('@student.tuke.sk','@tuke.sk')

# Lokality: jednotný zoznam (v2 porovnávala voľný text, "KVP" a "Sídlisko KVP" sa nezhodovali).
# Súradnice sú približné stredy lokalít – slúžia len na orientačnú mapu.
CAMPUS=('TUKE, Letná 9, Košice',48.7302,21.2456)
AREAS={'KVP':(48.7170,21.2170),'Terasa':(48.7160,21.2335),'Centrum':(48.7206,21.2580),'Ťahanovce':(48.7560,21.2650),
 'Nad jazerom':(48.6870,21.2960),'Furča':(48.7190,21.2930),'Juh':(48.7050,21.2570),'Prešov (mimo Košíc)':(48.9980,21.2400),'Iná lokalita':None}
PICKUPS={'KVP':'Zastávka MHD Trieda KVP','Terasa':'OC Optima, Moldavská cesta','Centrum':'Námestie osloboditeľov',
 'Ťahanovce':'Zastávka MHD Americká trieda','Nad jazerom':'OC Jazero, Napájadlá','Furča':'Trieda arm. gen. L. Svobodu',
 'Juh':'Južná trieda, zastávka MHD','Prešov (mimo Košíc)':'Prešov, autobusová stanica'}
SUS_Q=['Myslím si, že by som túto aplikáciu chcel(a) používať často.','Aplikácia mi pripadala zbytočne zložitá.',
 'Aplikácia sa mi používala jednoducho.','Na používanie aplikácie by som potreboval(a) pomoc technicky zdatnej osoby.',
 'Rôzne funkcie aplikácie boli podľa mňa dobre prepojené.','V aplikácii bolo podľa mňa príliš veľa nekonzistentností.',
 'Predpokladám, že väčšina ľudí by sa aplikáciu naučila používať veľmi rýchlo.','Aplikácia sa mi používala veľmi ťažkopádne.',
 'Pri používaní aplikácie som sa cítil(a) veľmi isto.','Predtým, než som mohol(la) aplikáciu používať, musel(a) som sa naučiť veľa vecí.']

def db():
 c=sqlite3.connect(DB,timeout=15); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON'); return c
with db() as c:
 c.executescript('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,name TEXT,email TEXT UNIQUE,password TEXT,area TEXT); CREATE TABLE IF NOT EXISTS lessons(id INTEGER PRIMARY KEY,uid INTEGER REFERENCES users(id),day INTEGER,start TEXT,end TEXT,title TEXT); CREATE TABLE IF NOT EXISTS rides(id INTEGER PRIMARY KEY,uid INTEGER REFERENCES users(id),day TEXT,departure TEXT,arrival TEXT,area TEXT,pickup TEXT,car TEXT,seats INTEGER,price INTEGER,direction TEXT); CREATE TABLE IF NOT EXISTS bookings(id INTEGER PRIMARY KEY,ride INTEGER REFERENCES rides(id) ON DELETE CASCADE,uid INTEGER REFERENCES users(id),status TEXT,UNIQUE(ride,uid)); CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY,booking INTEGER REFERENCES bookings(id) ON DELETE CASCADE,uid INTEGER REFERENCES users(id),body TEXT);
 CREATE TABLE IF NOT EXISTS chat_reads(uid INTEGER REFERENCES users(id),booking INTEGER REFERENCES bookings(id) ON DELETE CASCADE,last_id INTEGER NOT NULL DEFAULT 0,PRIMARY KEY(uid,booking));
 CREATE TABLE IF NOT EXISTS ratings(id INTEGER PRIMARY KEY,booking INTEGER REFERENCES bookings(id) ON DELETE CASCADE,uid INTEGER REFERENCES users(id),target INTEGER REFERENCES users(id),stars INTEGER,comment TEXT,UNIQUE(booking,uid));
 CREATE TABLE IF NOT EXISTS sus(id INTEGER PRIMARY KEY,created TEXT,role TEXT,answers TEXT,score REAL,comment TEXT);''')
 # migrácia: v2 mala ukážkové jazdy s nekonkrétnym miestom nástupu
 for a,p in PICKUPS.items():
  c.execute("UPDATE rides SET pickup=? WHERE pickup='Ukážkové miesto stretnutia' AND area=?",(p+' (ukážka)',a))

def rows(sql,args=()):
 with db() as c:return c.execute(sql,args).fetchall()
def one(sql,args=()):
 r=rows(sql,args);return r[0] if r else None
def val(k,n=200):return request.form.get(k,'').strip()[:n]
def clock(k):
 v=val(k) or (val(k+'_h')+':'+val(k+'_m'))
 return datetime.strptime(v,'%H:%M').strftime('%H:%M')
def mins(t):h,m=map(int,t.split(':'));return h*60+m
def fmt(m):return f'{m//60:02d}:{m%60:02d}'
def tuke(email):return email.lower().endswith(TUKE_DOMAINS)
def sus_score(ans):return sum((a-1) if i%2==0 else (5-a) for i,a in enumerate(ans))*2.5
def sus_grade(s):
 return 'vynikajúca (A)' if s>=80.3 else 'dobrá (B)' if s>=74 else 'priemerná (C)' if s>=68 else 'podpriemerná (D)' if s>=51 else 'nedostatočná (F)'

def geo(area,pickup,direction):
 """Orientačná mapa (OpenStreetMap, bez API kľúča) + odkaz na trasu v Google Maps."""
 place=f'{pickup}, {area.replace(" (mimo Košíc)","")}'+('' if 'Prešov' in area else ', Košice')
 o,d=(place,CAMPUS[0]) if direction=='to' else (CAMPUS[0],place)
 route='https://www.google.com/maps/dir/?api=1&travelmode=driving&origin='+quote_plus(o)+'&destination='+quote_plus(d)
 p=AREAS.get(area)
 if not p:return None,route
 lat=[p[0],CAMPUS[1]]; lon=[p[1],CAMPUS[2]]; pad=0.012
 bbox=f'{min(lon)-pad},{min(lat)-pad},{max(lon)+pad},{max(lat)+pad}'
 return f'https://www.openstreetmap.org/export/embed.html?bbox={bbox}&layer=mapnik&marker={p[0]},{p[1]}',route

@app.get('/chat/<int:bid>')
def chat(bid):
 u=session.get('uid'); b=one('SELECT b.*,r.uid owner FROM bookings b JOIN rides r ON r.id=b.ride WHERE b.id=?',(bid,))
 if not u or not b or u not in (b['uid'],b['owner']):abort(403)
 with db() as c:
  ms=c.execute('SELECT m.*,u.name FROM messages m JOIN users u ON u.id=m.uid WHERE booking=? ORDER BY m.id',(bid,)).fetchall()
  c.execute('INSERT INTO chat_reads(uid,booking,last_id) VALUES(?,?,?) ON CONFLICT(uid,booking) DO UPDATE SET last_id=max(last_id,excluded.last_id)',(u,bid,ms[-1]['id'] if ms else 0))
 return {'messages':[{'name':m['name'],'body':m['body'],'mine':m['uid']==u} for m in ms],'active':b['status'] in ('pending','accepted')}

# Viac ukážkových jázd z rôznych lokalít (tester: „viac jázd, ktoré môžu byť dostupné“).
DEMO=[('Martin (DEMO)','KVP','Škoda Octavia','07:20','07:45','15:30',3,100),('Lucia (DEMO)','Terasa','VW Golf','07:30','07:50','13:40',2,80),
 ('Jakub (DEMO)','Ťahanovce','Hyundai i30','07:10','07:35','15:20',3,100),('Simona (DEMO)','Nad jazerom','Renault Clio','07:25','07:50','17:10',2,120),
 ('Tomáš (DEMO)','Prešov (mimo Košíc)','Škoda Fabia','06:40','07:35','15:40',4,250),('Peter (DEMO)','Centrum','Toyota Corolla','09:05','09:20','12:30',1,50),
 ('Eva (DEMO)','KVP','Kia Ceed','09:35','10:00','17:10',3,100),('Nina (DEMO)','Furča','Peugeot 208','10:20','10:45','15:30',2,100)]
def seed_demo(selected_day):
 if os.environ.get('DEMO_RIDES','1')!='1':return
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  for name,area,car,dep,arr,back,seats,price in DEMO:
   email=name.split()[0].lower()+'@demo.invalid'
   c.execute('INSERT OR IGNORE INTO users(name,email,password,area) VALUES(?,?,?,?)',(name,email,'!',area))
   uid=c.execute('SELECT id FROM users WHERE email=?',(email,)).fetchone()[0]
   ret_end=fmt(mins(back)+(mins(arr)-mins(dep)))
   for day in sorted({(date.today()+timedelta(days=o)).isoformat() for o in range(7)} | {selected_day}):
    if date.fromisoformat(day).weekday()>4:continue
    for direction,start,end in [('to',dep,arr),('from',back,ret_end)]:
     if not c.execute('SELECT 1 FROM rides WHERE uid=? AND day=? AND direction=?',(uid,day,direction)).fetchone():
      c.execute('INSERT INTO rides(uid,day,departure,arrival,area,pickup,car,seats,price,direction) VALUES(?,?,?,?,?,?,?,?,?,?)',(uid,day,start,end,area,PICKUPS[area]+' (ukážka)',car,seats,price,direction))
def seed_schedule_demo(user, lessons):
 if os.environ.get('DEMO_RIDES','1')!='1':return
 area=user['area'] if user['area'] in PICKUPS else 'KVP'
 with db() as c:
  c.execute('BEGIN IMMEDIATE')
  email='schedule-'+str(user['id'])+'@demo.invalid'
  c.execute('INSERT OR IGNORE INTO users(name,email,password,area) VALUES(?,?,?,?)',('Alex (DEMO)',email,'!',user['area']))
  uid=c.execute('SELECT id FROM users WHERE email=?',(email,)).fetchone()[0]
  for offset in range(14):
   d=date.today()+timedelta(days=offset); ls=[l for l in lessons if l['day']==d.weekday()]
   if not ls:continue
   for direction, start, end in [('to',mins(min(l['start'] for l in ls))-40,mins(min(l['start'] for l in ls))-15),('from',mins(max(l['end'] for l in ls))+15,mins(max(l['end'] for l in ls))+40)]:
    if not 0<=start<end<1440:continue
    if d==date.today() and start<=datetime.now().hour*60+datetime.now().minute:continue
    if not c.execute('SELECT 1 FROM rides WHERE uid=? AND day=? AND direction=? AND departure=? AND arrival=?',(uid,d.isoformat(),direction,fmt(start),fmt(end))).fetchone():
     c.execute('INSERT INTO rides(uid,day,departure,arrival,area,pickup,car,seats,price,direction) VALUES(?,?,?,?,?,?,?,?,?,?)',(uid,d.isoformat(),fmt(start),fmt(end),user['area'],PICKUPS.get(area,'Zastávka MHD')+' (ukážka)','Škoda Fabia',3,100,direction))

@app.before_request
def guard():
 if 'csrf' not in session:session['csrf']=secrets.token_hex(24)
 if request.method=='POST' and not secrets.compare_digest(session['csrf'],request.form.get('csrf','')):abort(403)

@app.post('/action')
def action():
 a=val('action'); u=session.get('uid'); dest=val('back') or '/'; dest=dest if dest.startswith('/') and not dest.startswith('//') else '/'
 try:
  with db() as c:
   c.execute('BEGIN IMMEDIATE')
   if a=='register':
    email=val('email').lower(); pw=val('password'); name=val('name'); area=val('area')
    if '@' not in email or len(pw)<8 or not name or area not in AREAS:raise ValueError('Vyplň údaje, vyber lokalitu a heslo aspoň 8 znakov.')
    if REQUIRE_TUKE and not tuke(email):raise ValueError('Registrácia je len pre študentský e-mail @student.tuke.sk alebo @tuke.sk.')
    session['uid']=c.execute('INSERT INTO users(name,email,password,area) VALUES(?,?,?,?)',(name,email,generate_password_hash(pw),area)).lastrowid
   elif a=='login':
    x=c.execute('SELECT * FROM users WHERE email=?',(val('email').lower(),)).fetchone()
    if not x or not check_password_hash(x['password'],val('password')):raise ValueError('Nesprávne prihlasovacie údaje.')
    session['uid']=x['id']
   elif a=='logout':session.clear()
   elif not u:abort(401)
   elif a=='area':
    if val('area') not in AREAS:raise ValueError('Vyber lokalitu zo zoznamu.')
    c.execute('UPDATE users SET area=? WHERE id=?',(val('area'),u))
   elif a=='lesson':
    d=int(val('weekday')); s=clock('start'); e=clock('end')
    if d not in range(7) or s>=e or not val('title'):raise ValueError('Skontroluj predmet a čas (koniec musí byť po začiatku).')
    c.execute('INSERT INTO lessons(uid,day,start,end,title) VALUES(?,?,?,?,?)',(u,d,s,e,val('title')))
   elif a=='delete_lesson':c.execute('DELETE FROM lessons WHERE id=? AND uid=?',(val('id'),u))
   elif a in ('ride','edit'):
    d=date.fromisoformat(val('day')); s=clock('departure'); e=clock('arrival'); seats=int(val('seats')); price=round(float(val('price').replace(',','.'))*100); direction=val('direction'); area=val('area'); pickup=val('pickup'); car=val('car')
    if d<date.today() or s>=e or not 1<=seats<=4 or not 0<=price<=1000 or direction not in ('to','from') or area not in AREAS or not all((pickup,car)):raise ValueError('Skontroluj dátum, časy, lokalitu, miesto nástupu, vozidlo, miesta a príspevok (0–10 €).')
    data=(d.isoformat(),s,e,area,pickup,car,seats,price,direction)
    if a=='ride':
     c.execute('INSERT INTO rides(uid,day,departure,arrival,area,pickup,car,seats,price,direction) VALUES(?,?,?,?,?,?,?,?,?,?)',(u,*data))
     dest='/?tab=rides&day='+d.isoformat()+'&direction='+direction
    else:
     rid=val('id'); count=c.execute("SELECT count(*) FROM bookings WHERE ride=? AND status IN ('pending','accepted')",(rid,)).fetchone()[0]
     if count:raise ValueError('Najprv vyrieš aktívne rezervácie; jazdu s nimi nemožno meniť.')
     c.execute('UPDATE rides SET day=?,departure=?,arrival=?,area=?,pickup=?,car=?,seats=?,price=?,direction=? WHERE id=? AND uid=?',(*data,rid,u))
   elif a=='delete_ride':
    rid=val('id'); count=c.execute("SELECT count(*) FROM bookings WHERE ride=? AND status IN ('pending','accepted')",(rid,)).fetchone()[0]
    if count:raise ValueError('Najprv zruš aktívne rezervácie.')
    c.execute('DELETE FROM rides WHERE id=? AND uid=?',(rid,u))
   elif a=='book':
    rid=val('id'); r=c.execute('SELECT * FROM rides WHERE id=?',(rid,)).fetchone(); count=c.execute("SELECT count(*) FROM bookings WHERE ride=? AND status IN ('pending','accepted')",(rid,)).fetchone()[0]
    if not r or r['uid']==u or r['day']<date.today().isoformat() or count>=r['seats']:raise ValueError('Jazda nie je dostupná.')
    c.execute("INSERT INTO bookings(ride,uid,status) VALUES(?,?,'pending') ON CONFLICT(ride,uid) DO UPDATE SET status='pending' WHERE status IN ('cancelled','rejected')",(rid,u))
    bid=c.execute('SELECT id FROM bookings WHERE ride=? AND uid=?',(rid,u)).fetchone()[0]
    if c.execute('SELECT email FROM users WHERE id=?',(r['uid'],)).fetchone()[0].endswith('@demo.invalid'):
     c.execute("UPDATE bookings SET status='accepted' WHERE id=?",(bid,))
     if not c.execute('SELECT 1 FROM messages WHERE booking=?',(bid,)).fetchone():
      c.execute('INSERT INTO messages(booking,uid,body) VALUES(?,?,?)',(bid,r['uid'],f"[Automatická DEMO správa] Ahoj! Rezervácia je potvrdená. Vyzdvihnem ťa {r['day']} o {r['departure']} – {r['pickup']}. Nejde o skutočnú jazdu."))
    flash('Žiadosť odoslaná. Miesto a čas nástupu nájdeš v Rezerváciách, detaily dohodneš v chate.')
    dest='/?tab=bookings'
   elif a=='rate':
    b=c.execute('SELECT b.*,r.uid owner,r.day,u.email oemail FROM bookings b JOIN rides r ON r.id=b.ride JOIN users u ON u.id=r.uid WHERE b.id=?',(val('id'),)).fetchone()
    stars=int(val('stars') or 0)
    if not b or u not in (b['uid'],b['owner']) or b['status']!='accepted' or not 1<=stars<=5:raise ValueError('Hodnotenie nie je možné.')
    if b['day']>date.today().isoformat() and not b['oemail'].endswith('@demo.invalid'):raise ValueError('Jazdu môžeš ohodnotiť až po jej uskutočnení.')
    target=b['owner'] if u==b['uid'] else b['uid']
    c.execute('INSERT INTO ratings(booking,uid,target,stars,comment) VALUES(?,?,?,?,?) ON CONFLICT(booking,uid) DO UPDATE SET stars=excluded.stars,comment=excluded.comment',(b['id'],u,target,stars,val('comment',300)))
    flash('Ďakujeme za hodnotenie!')
   elif a in ('accept','reject','cancel','message'):
    b=c.execute('SELECT b.*,r.uid owner FROM bookings b JOIN rides r ON r.id=b.ride WHERE b.id=?',(val('id'),)).fetchone()
    if not b or u not in (b['uid'],b['owner']):abort(403)
    if a=='message':
     if val('body',1000) and b['status'] in ('pending','accepted'):
      c.execute('INSERT INTO messages(booking,uid,body) VALUES(?,?,?)',(b['id'],u,val('body',1000)))
      if c.execute('SELECT email FROM users WHERE id=?',(b['owner'],)).fetchone()[0].endswith('@demo.invalid'):
       c.execute('INSERT INTO messages(booking,uid,body) VALUES(?,?,?)',(b['id'],b['owner'],'[Automatická DEMO odpoveď] Ďakujem za správu! Som simulovaný vodič – pri skutočnej jazde si tu presný čas a miesto nástupu potvrdíte s vodičom.'))
    elif a=='cancel':c.execute("UPDATE bookings SET status='cancelled' WHERE id=? AND status IN ('pending','accepted')",(b['id'],))
    elif u==b['owner'] and b['status']=='pending':c.execute('UPDATE bookings SET status=? WHERE id=?',('accepted' if a=='accept' else 'rejected',b['id']))
    else:abort(403)
  if a not in ('book','rate'):flash('Zmena uložená.')
 except (ValueError,sqlite3.IntegrityError,OverflowError) as e:flash(str(e) if isinstance(e,ValueError) else 'Údaj už existuje alebo nie je platný.')
 return redirect(dest)

@app.get('/')
def home():
 u=session.get('uid'); user=one('SELECT * FROM users WHERE id=?',(u,)) if u else None; tab=request.args.get('tab','rides'); day=request.args.get('day',''); direction=request.args.get('direction','all'); lessons=rows('SELECT * FROM lessons WHERE uid=? ORDER BY day,start',(u,)); rides=[]; alternatives=[]; mine=[]; bookings=[]; messages={}; edit=None; rated=set()
 selected_ride=request.args.get('ride',type=int) if tab=='rides' else None
 search_time=request.args.get('time','') or (request.args.get('time_h','')+':'+request.args.get('time_m','00') if request.args.get('time_h') else '')
 window=request.args.get('window','60'); area_filter=request.args.get('area','').strip(); demo=request.args.get('demo','1')
 if window not in ('15','30','60','120'):window='60'
 try:
  if search_time:search_time=datetime.strptime(search_time,'%H:%M').strftime('%H:%M')
 except ValueError:search_time=''
 if user:
  try:
   if day: day=date.fromisoformat(day).isoformat()
  except ValueError:day=''
  if direction not in ('all','to','from'):direction='all'
  seed_demo(day or date.today().isoformat())
  seed_schedule_demo(user,lessons)
  ratings={r['target']:(r['a'],r['n']) for r in rows('SELECT target,round(avg(stars),1) a,count(*) n FROM ratings GROUP BY target')}
  for r in rows('SELECT r.*,u.name,u.email,(SELECT count(*) FROM bookings b WHERE b.ride=r.id AND b.status IN (\'pending\',\'accepted\')) occupied FROM rides r JOIN users u ON u.id=r.uid WHERE r.day>=? AND (?=\'\' OR r.day=?) AND (?=\'all\' OR r.direction=?)',(date.today().isoformat(),day,day,direction,direction)):
   if selected_ride is not None and r['id']!=selected_ride:continue
   r=dict(r); r['own']=r['uid']==u; ls=[l for l in lessons if l['day']==date.fromisoformat(r['day']).weekday()]; target=(min(l['start'] for l in ls) if r['direction']=='to' else max(l['end'] for l in ls)) if ls else None; r['demo']=r['email'].endswith('@demo.invalid')
   if r['email'].startswith('schedule-') and r['email']!=f'schedule-{u}@demo.invalid':continue
   if demo=='0' and r['demo']:continue
   if r['day']==date.today().isoformat() and mins(r['departure'])<=datetime.now().hour*60+datetime.now().minute:continue
   outside=(area_filter and area_filter.casefold() not in r['area'].casefold()) or (search_time and abs(mins(r['departure'])-mins(search_time))>int(window))
   delta=(mins(target)-mins(r['arrival']) if r['direction']=='to' else mins(r['departure'])-mins(target)) if target else None
   same_area=r['area'].strip().casefold()==user['area'].strip().casefold()
   r['match']=delta is not None and 0<=delta<=60 and same_area and not r['own'] and r['seats']>r['occupied']
   r['fallback']=delta is not None and delta>=0 and not r['own'] and r['seats']>r['occupied']
   r['score']=abs(delta-15) if delta is not None else 9999
   r['note']='Bez vyučovania v tento deň' if delta is None else (f'Príchod {delta} min pred vyučovaním' if r['direction']=='to' and delta>=0 else f'Odchod {delta} min po vyučovaní' if delta>=0 else 'Čas koliduje s vyučovaním')
   if not same_area:r['note']+=' · Iná lokalita'
   if r['match']:r['note']='Odporúčaná podľa rozvrhu · '+r['note']
   r['map'],r['route']=geo(r['area'],r['pickup'],r['direction']); r['tuke']=tuke(r['email']); r['rating']=ratings.get(r['uid'])
   (alternatives if outside else rides).append(r)
  rides.sort(key=lambda r:(not r['match'],r['demo'],r['day'],abs(mins(r['departure'])-mins(search_time)) if search_time else r['score'],r['departure']));mine=rows('SELECT * FROM rides WHERE uid=? ORDER BY day',(u,))
  bookings=[dict(b) for b in rows('SELECT b.*,r.uid owner,r.day,r.departure,r.arrival,r.pickup,r.area,r.price,r.direction,r.car,p.name passenger,d.name driver,d.email demail FROM bookings b JOIN rides r ON r.id=b.ride JOIN users p ON p.id=b.uid JOIN users d ON d.id=r.uid WHERE b.uid=? OR r.uid=? ORDER BY b.id DESC',(u,u))]
  for b in bookings:
   b['map'],b['route']=geo(b['area'],b['pickup'],b['direction']); b['can_rate']=b['status']=='accepted' and (b['day']<=date.today().isoformat() or b['demail'].endswith('@demo.invalid'))
  rated={r['booking'] for r in rows('SELECT booking FROM ratings WHERE uid=?',(u,))}
  messages={b['id']:rows('SELECT m.*,u.name FROM messages m JOIN users u ON u.id=m.uid WHERE booking=? ORDER BY m.id',(b['id'],)) for b in bookings};edit=one('SELECT * FROM rides WHERE id=? AND uid=?',(request.args.get('edit'),u))
 unread=one("SELECT count(*) n FROM messages m JOIN bookings b ON b.id=m.booking JOIN rides r ON r.id=b.ride LEFT JOIN chat_reads cr ON cr.booking=b.id AND cr.uid=? WHERE (b.uid=? OR r.uid=?) AND m.uid!=? AND m.id>coalesce(cr.last_id,0)",(u,u,u,u))['n'] if user else 0
 return render_template_string(T,selected_ride=selected_ride,alternatives=alternatives,search_time=search_time,window=window,area_filter=area_filter,demo=demo,unread=unread,user=user,tab=tab,day=day,direction=direction,lessons=lessons,rides=rides,mine=mine,bookings=bookings,messages=messages,edit=edit,rated=rated,today=date.today().isoformat(),days=['Po','Ut','St','Št','Pi','So','Ne'],statuses={'pending':'Čaká na potvrdenie vodiča','accepted':'Potvrdená','rejected':'Zamietnutá','cancelled':'Zrušená'},areas=list(AREAS),pickups=PICKUPS,is_tuke=tuke(user['email']) if user else False)

@app.route('/sus',methods=['GET','POST'])
def sus():
 if request.method=='POST':
  try:
   ans=[int(request.form.get(f'q{i}','')) for i in range(1,11)]
   if not all(1<=a<=5 for a in ans):raise ValueError
  except ValueError:
   flash('Odpovedz prosím na všetkých 10 výrokov.');return redirect('/sus')
  s=sus_score(ans)
  with db() as c:c.execute('INSERT INTO sus(created,role,answers,score,comment) VALUES(?,?,?,?,?)',(datetime.now().isoformat(timespec='seconds'),val('role',40),','.join(map(str,ans)),s,val('comment',600)))
  print('SUS_RESPONSE;'+datetime.now().isoformat(timespec='seconds')+';'+val('role',40)+';'+';'.join(map(str,ans))+f';{s}',flush=True)  # záloha v logoch (free hosting nemá trvalý disk)
  return render_template_string(SUS_DONE,score=s,grade=sus_grade(s))
 return render_template_string(SUS_T,q=SUS_Q)

@app.get('/sus/vysledky')
def sus_results():
 rs=rows('SELECT * FROM sus ORDER BY id'); sc=[r['score'] for r in rs]
 st=dict(n=len(sc),mean=round(statistics.mean(sc),1) if sc else None,median=statistics.median(sc) if sc else None,mn=min(sc) if sc else None,mx=max(sc) if sc else None)
 per=[round(statistics.mean(int(r['answers'].split(',')[i]) for r in rs),2) for i in range(10)] if rs else []
 return render_template_string(SUS_R,rs=rs,st=st,grade=sus_grade(st['mean']) if sc else '',per=per,q=SUS_Q)

@app.get('/sus/export.csv')
def sus_export():
 out='id;datum;rola;'+';'.join(f'Q{i}' for i in range(1,11))+';SUS;komentar\n'
 for r in rows('SELECT * FROM sus ORDER BY id'):out+=f"{r['id']};{r['created']};{r['role']};{r['answers'].replace(',',';')};{r['score']};{(r['comment'] or '').replace(';',',').replace(chr(10),' ')}\n"
 return Response('﻿'+out,mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=sus_vysledky.csv'})

@app.get('/pomoc')
def help_page():return render_template_string(HELP_T,user=one('SELECT * FROM users WHERE id=?',(session.get('uid'),)) if session.get('uid') else None)

CSS='''*{box-sizing:border-box}body{margin:0;background:#f1f5f9;color:#14243a;font:16px system-ui}header{background:#10263b;color:white;padding:22px max(5%,calc((100% - 1050px)/2));display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px}header b{font-size:25px;color:#75e8d4}header a{color:#cfe9e4;margin-left:14px;font-size:14px}main{max-width:1050px;margin:auto;padding:24px}nav{display:flex;flex-wrap:wrap;gap:12px;margin:20px 0}a{color:#08796d}nav a,button,.btn{background:#08796d;color:white;border:0;border-radius:9px;padding:12px;text-decoration:none;cursor:pointer;font:inherit;display:inline-block}nav a.on{background:#10263b}article,form.panel{background:white;border:1px solid #dce5ec;border-radius:16px;padding:20px;margin:14px 0}label{display:block;margin:10px 0;font-weight:600}input,select,textarea{display:block;width:100%;padding:10px;border:1px solid #aebdca;border-radius:8px;font:inherit;font-weight:400;margin-top:4px}button{margin:5px 0}form.inline{display:inline-block;margin-right:8px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}.muted{color:#53677a}.notice{background:#d9f5ef;padding:14px;border-radius:10px}.warn{background:#fff4d6;padding:12px;border-radius:10px}h1{font-size:32px}small,.hint{display:block;font-weight:400;color:#53677a;font-size:13px;margin-top:4px}.tp{display:flex;gap:6px;align-items:center;margin-top:4px}.tp select{width:auto;min-width:80px;margin:0}.badge{display:inline-block;padding:3px 9px;border-radius:20px;font-size:12px;font-weight:700;background:#d9f5ef;color:#065f55;margin-right:4px}.badge.demo{background:#fff1c2;color:#7a5b00}.badge.gray{background:#e7edf2;color:#53677a}.pick{background:#f3faf8;border-left:4px solid #08796d;padding:10px 12px;border-radius:8px;margin:10px 0}details summary{cursor:pointer;color:#08796d;font-weight:600;margin:8px 0}iframe{width:100%;height:220px;border:1px solid #dce5ec;border-radius:10px}.likert{display:flex;gap:6px;flex-wrap:wrap}.likert label{font-weight:400;display:flex;align-items:center;gap:4px;margin:4px 8px 4px 0}.likert input{width:auto;display:inline;margin:0}table{border-collapse:collapse;width:100%;background:white}td,th{border:1px solid #dce5ec;padding:8px;text-align:left}.big{font-size:44px;font-weight:800;color:#08796d}'''
HEAD='<!doctype html><html lang="sk"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>TUKE RideSync</title><style>'+CSS+'</style><header><div><b>TUKE RideSync</b><div>Spoločná cesta. Menej áut na kampuse.</div></div><div><a href="/">Aplikácia</a><a href="/pomoc">Ako to funguje</a><a href="/sus">Dotazník SUS</a></div></header><main>{% for msg in get_flashed_messages() %}<p class="notice">{{msg}}</p>{% endfor %}'
FOOT='<footer class="muted">TUKE RideSync · študentský pilot (MVP v3) · nie je oficiálnou službou TUKE · <a href="/pomoc">Pomoc a FAQ</a></footer></main></html>'

MACROS='''{% macro hidden(a,id='',back='/') %}<input type="hidden" name="csrf" value="{{session.csrf}}"><input type="hidden" name="action" value="{{a}}"><input type="hidden" name="id" value="{{id}}"><input type="hidden" name="back" value="{{back}}">{% endmacro %}
{% macro btn(a,id,label,back) %}<form class="inline" method="post" action="/action">{{hidden(a,id,back)}}<button>{{label}}</button></form>{% endmacro %}
{% macro tpick(name,value='',empty=False) %}<span class="tp"><select name="{{name}}_h" aria-label="Hodina" data-tp="{{name}}">{% if empty %}<option value="">--</option>{% endif %}{% for h in range(5,23) %}{% set hh='%02d'|format(h) %}<option {{'selected' if value[:2]==hh}}>{{hh}}</option>{% endfor %}</select><b>:</b><select name="{{name}}_m" aria-label="Minúty" data-tp="{{name}}">{% for m in range(0,60,5) %}{% set mm='%02d'|format(m) %}<option {{'selected' if value[3:5]==mm}}>{{mm}}</option>{% endfor %}</select></span>{% endmacro %}
{% macro areasel(name,value) %}<select name="{{name}}" required>{% for a in areas %}<option {{'selected' if a==value}}>{{a}}</option>{% endfor %}</select>{% endmacro %}
{% macro mapbox(x) %}<details><summary>🗺 Mapa a trasa</summary>{% if x.map %}<iframe loading="lazy" title="Mapa lokality" src="{{x.map}}"></iframe>{% endif %}<p><a class="btn" href="{{x.route}}" target="_blank" rel="noopener">Otvoriť trasu v Google Maps</a></p><small>Značka ukazuje približnú polohu lokality. Presné miesto nástupu: {{x.pickup}}.</small></details>{% endmacro %}'''

T=HEAD+MACROS+'''{% if not user %}<h1>Dochádzaj spolu na TUKE</h1><p>Webová služba pre hlavný kampus v Košiciach. Nájdeme ti spolujazdu podľa tvojho rozvrhu a lokality – menej áut, menej hľadania parkovania.</p>
<div class="grid"><article><b>1. Zadaj rozvrh</b><small>Predmety a časy – čas vyberieš z rozbaľovacích zoznamov.</small></article><article><b>2. Vyber jazdu</b><small>Odporúčané jazdy prídu 0–60 min pred prvou hodinou.</small></article><article><b>3. Dohodni sa v chate</b><small>Uvidíš presné miesto a čas nástupu aj trasu na mape.</small></article></div>
<div class="grid"><form class="panel" method="post" action="/action">{{hidden('register')}}<h2>Registrácia</h2><label>Meno<input name="name" required></label><label>E-mail<input type="email" name="email" required placeholder="meno.priezvisko@student.tuke.sk"><span class="hint">Účty so študentským e-mailom TUKE dostanú označenie „TUKE e-mail“.</span></label><label>Odkiaľ dochádzaš?{{areasel('area','KVP')}}</label><label>Heslo<input type="password" name="password" minlength="8" required><span class="hint">Aspoň 8 znakov.</span></label><button>Vytvoriť účet</button></form><form class="panel" method="post" action="/action">{{hidden('login')}}<h2>Prihlásenie</h2><label>E-mail<input type="email" name="email" required></label><label>Heslo<input type="password" name="password" required></label><button>Prihlásiť sa</button><p class="muted">Testuješ aplikáciu? Po vyskúšaní vyplň prosím <a href="/sus">krátky dotazník SUS</a> (2 min).</p></form></div>
{% else %}<p>Ahoj, <b>{{user.name}}</b> · {{user.area}} · {% if is_tuke %}<span class="badge">TUKE e-mail ✓</span>{% else %}<span class="badge gray">neoverený účet</span>{% endif %}</p>
{% if user.area not in areas %}<form class="panel warn" method="post" action="/action">{{hidden('area','','/?tab='~tab)}}<b>Vyber lokalitu zo zoznamu</b> – bez toho nevieme presne porovnať jazdy.{{areasel('area','KVP')}}<button>Uložiť lokalitu</button></form>{% endif %}
<nav>{% for k,l in [('rides','Nájsť jazdu'),('schedule','Rozvrh'),('offer','Ponúknuť jazdu'),('mine','Moje jazdy')] %}<a href="/?tab={{k}}" class="{{'on' if tab==k}}">{{l}}</a>{% endfor %}<a href="/?tab=bookings" class="{{'on' if tab=='bookings'}}">Rezervácie ({{bookings|selectattr('status','in',['pending','accepted'])|list|length}})</a><a href="/?tab=chat" class="{{'on' if tab=='chat'}}">Správy ({{unread}})</a><form class="inline" method="post" action="/action" style="margin-left:auto">{{hidden('logout','','/')}}<button style="background:#53677a;margin:0">Odhlásiť</button></form></nav>
{% if tab=='schedule' %}<h1>Môj rozvrh</h1><p class="muted">Manuálny týždenný rozvrh (integrácia s MAIS je plánovaná). Čas vyberieš z rozbaľovacích zoznamov – koniec sa automaticky nastaví na +90 min.</p>
<form class="panel" method="post" action="/action">{{hidden('lesson','','/?tab=schedule')}}<label>Predmet<input name="title" required placeholder="napr. Databázové systémy"></label><label>Deň<select name="weekday">{% for d in ['Pondelok','Utorok','Streda','Štvrtok','Piatok'] %}<option value="{{loop.index0}}">{{d}}</option>{% endfor %}</select></label><div class="grid"><label>Začiatok{{tpick('start','07:30')}}</label><label>Koniec{{tpick('end','09:00')}}</label></div><button>Pridať predmet</button></form>
<script>const sh=document.querySelector('[name=start_h]'),sm=document.querySelector('[name=start_m]'),eh=document.querySelector('[name=end_h]'),em=document.querySelector('[name=end_m]');let touched=false;[eh,em].forEach(x=>x.addEventListener('change',()=>touched=true));function upd(){if(touched)return;let t=(+sh.value)*60+(+sm.value)+90;t=Math.min(t,22*60+55);eh.value=String(Math.floor(t/60)).padStart(2,'0');em.value=String(t%60).padStart(2,'0');}sh.addEventListener('change',upd);sm.addEventListener('change',upd);</script>
{% for l in lessons %}<article>{{days[l.day]}} · {{l.start}}–{{l.end}} · <b>{{l.title}}</b> {{btn('delete_lesson',l.id,'Odstrániť','/?tab=schedule')}}</article>{% endfor %}
{% if lessons %}<h2>Odporúčané jazdy podľa rozvrhu</h2>{% for r in rides if r.match %}<article><strong>{{r.note}}</strong><p>{{r.day}} · {{r.departure}}–{{r.arrival}} · {{r.area}} · {{r.name}}</p><a href="/?tab=rides&ride={{r.id}}#ride-{{r.id}}">Zobraziť a rezervovať jazdu</a></article>{% else %}<p>Zatiaľ nie je presná zhoda. Alternatívy môžu byť z inej lokality alebo mimo ideálneho času.</p>{% for a in rides if a.fallback %}{% if loop.index<=6 %}<article>{{a.note}} · {{a.day}} · {{a.departure}}–{{a.arrival}} · {{a.area}} {% if a.demo %}· DEMO{% endif %} <a href="/?tab=rides&ride={{a.id}}#ride-{{a.id}}">Zobraziť jazdu</a></article>{% endif %}{% endfor %}{% endfor %}{% endif %}
{% elif tab=='offer' %}<h1>{{'Upraviť' if edit else 'Ponúknuť'}} jazdu</h1><form class="panel" method="post" action="/action">{{hidden('edit' if edit else 'ride',edit.id if edit else '', '/?tab=mine')}}
<label>Dátum<input type="date" name="day" min="{{today}}" value="{{edit.day if edit else today}}" required></label><label>Smer<select name="direction"><option value="to" {{'selected' if edit and edit.direction=='to'}}>Na kampus</option><option value="from" {{'selected' if edit and edit.direction=='from'}}>Z kampusu</option></select></label>
<label>Lokalita mimo kampusu{{areasel('area',edit.area if edit else user.area)}}</label><label>Presné verejné miesto nástupu / výstupu<input name="pickup" list="pickups" value="{{edit.pickup if edit else ''}}" required placeholder="napr. Zastávka MHD Trieda KVP"><span class="hint">Konkrétne, verejné a ľahko nájditeľné miesto (zastávka, obchodné centrum). Spolujazdec ho uvidí aj na mape.</span></label><datalist id="pickups">{% for a,p in pickups.items() %}<option value="{{p}}">{{a}}</option>{% endfor %}</datalist>
<div class="grid"><label>Čas odchodu z miesta nástupu{{tpick('departure',edit.departure if edit else '07:30')}}</label><label>Predpokladaný príchod{{tpick('arrival',edit.arrival if edit else '07:55')}}<span class="hint">Na kampus = príchod na TUKE (Letná); z kampusu = príchod do lokality.</span></label></div>
<label>Auto<input name="car" value="{{edit.car if edit else ''}}" required placeholder="napr. Škoda Octavia, sivá"></label><label>Voľné miesta<input type="number" name="seats" min="1" max="4" value="{{edit.seats if edit else 2}}" required></label>
<label>Príspevok na palivo (€) – za 1 osobu a 1 jazdu<input type="number" name="price" min="0" max="10" step="0.10" value="{{'%.2f'|format(edit.price/100) if edit else '1.00'}}" required><span class="hint">Nie je to zárobok, len delenie nákladov (max 10 €). Platí sa vodičovi priamo (hotovosť / prevod), aplikácia platby nespracúva.</span></label><button>Uložiť jazdu</button></form>
{% elif tab=='mine' %}<h1>Moje ponuky</h1>{% for r in mine %}<article>{{r.day}} · {{r.departure}}–{{r.arrival}} · {{r.area}} · {{r.pickup}} · {{r.car}} <a href="/?tab=offer&edit={{r.id}}">Upraviť</a> {{btn('delete_ride',r.id,'Zmazať','/?tab=mine')}}</article>{% else %}<p>Zatiaľ nemáš ponuky. <a href="/?tab=offer">Ponúknuť jazdu</a></p>{% endfor %}
{% elif tab=='chat' %}<h1>Správy</h1><p>Vyber konverzáciu k rezervácii. Tu si s vodičom potvrdíte presné miesto a čas.</p><div class="grid"><section>{% for b in bookings %}<article><a href="/?tab=chat&booking={{b.id}}">{{b.passenger if b.owner==user.id else b.driver}}</a><p>{{b.day}} · {{b.departure}} · {{b.area}} · {{statuses[b.status]}}</p></article>{% else %}<p>Najprv požiadaj o miesto v jazde.</p>{% endfor %}</section><section>{% for b in bookings if request.args.get('booking')==b.id|string %}<article><h2>{{b.passenger if b.owner==user.id else b.driver}}</h2><p class="pick">📍 {{b.pickup}} · 🕒 {{b.day}} o {{b.departure}}</p><div id="thread" style="max-height:420px;overflow:auto" aria-live="polite"></div><p id="chat-error" role="status"></p><form id="chat-form" method="post" action="/action">{{hidden('message',b.id,'/?tab=chat&booking='~b.id)}}<label>Správa<input name="body" maxlength="1000" required autocomplete="off"></label><button>Odoslať</button></form><script>
const thread=document.getElementById('thread'), form=document.getElementById('chat-form'), err=document.getElementById('chat-error'); let last='';
async function refresh(){try{const r=await fetch('/chat/{{b.id}}',{cache:'no-store'});if(!r.ok)throw Error();const d=await r.json();const key=JSON.stringify(d.messages);if(key!==last){thread.replaceChildren();for(const m of d.messages){const p=document.createElement('p');p.style.cssText='padding:12px;border-radius:12px;overflow-wrap:anywhere;white-space:pre-wrap;background:'+(m.mine?'#d9f5ef':'#eef2f6')+';margin-'+(m.mine?'left':'right')+':15%';p.textContent=m.name+': '+m.body;thread.append(p);}thread.scrollTop=thread.scrollHeight;last=key;}form.hidden=!d.active;err.textContent=d.active?'':'Konverzácia je uzavretá.';}catch(e){err.textContent='Správy sa nepodarilo načítať. Skús obnoviť stránku.';}}
refresh();setInterval(refresh,3000);
</script></article>{% endfor %}</section></div>
{% elif tab=='bookings' %}<h1>Rezervácie</h1>{% for b in bookings %}<article><h3>{{b.day}} · {{'Na kampus' if b.direction=='to' else 'Z kampusu'}} · {{b.area}}</h3><p><b>{{statuses[b.status]}}</b> · {{'Spolujazdec: '+b.passenger if b.owner==user.id else 'Vodič: '+b.driver}} · {{b.car}}</p>
<div class="pick"><b>Kde a kedy ťa vyzdvihne</b><br>📍 {{b.pickup}}<br>🕒 {{b.day}} o {{b.departure}} (príchod {{b.arrival}}) · 💶 {{'%.2f'|format(b.price/100)}} € vodičovi</div>{{mapbox(b)}}
{% if b.status=='pending' and b.owner==user.id %}{{btn('accept',b.id,'Potvrdiť','/?tab=bookings')}}{{btn('reject',b.id,'Zamietnuť','/?tab=bookings')}}{% endif %}{% if b.status in ['pending','accepted'] %}{{btn('cancel',b.id,'Zrušiť','/?tab=bookings')}} <a class="btn" href="/?tab=chat&booking={{b.id}}">Otvoriť chat</a>{% endif %}
{% if b.can_rate and b.id not in rated %}<form class="inline" method="post" action="/action">{{hidden('rate',b.id,'/?tab=bookings')}}<label>Ohodnoť {{'spolujazdca' if b.owner==user.id else 'vodiča'}}<select name="stars">{% for s in [5,4,3,2,1] %}<option value="{{s}}">{{'★'*s}}</option>{% endfor %}</select></label><button>Ohodnotiť</button></form>{% elif b.id in rated %}<p class="muted">Ďakujeme, jazdu si už ohodnotil(a).</p>{% endif %}</article>{% else %}<p>Zatiaľ nemáš rezervácie. <a href="/?tab=rides">Nájsť jazdu</a></p>{% endfor %}
{% else %}<h1>{{'Detail vybranej jazdy' if selected_ride is not none else 'Jazdy pre teba'}}</h1>{% if selected_ride is not none %}<p><a href="/?tab=schedule">← Späť na rozvrh</a> · <a href="/?tab=rides">Všetky jazdy</a></p>{% else %}{% if lessons %}<p class="notice">Odporúčané jazdy podľa tvojho rozvrhu a lokality sú zoradené ako prvé. Ideálny príchod je 15 minút pred prvým predmetom.</p>{% else %}<p class="notice"><a href="/?tab=schedule">Pridaj rozvrh</a> a získaj osobné odporúčania.</p>{% endif %}
<form class="panel" method="get"><input type="hidden" name="tab" value="rides"><div class="grid"><label>Dátum<input type="date" name="day" value="{{day}}" min="{{today}}"><span class="hint">Prázdne = všetky budúce jazdy.</span></label><label>Smer<select name="direction"><option value="all" {{'selected' if direction=='all'}}>Oba smery</option><option value="to" {{'selected' if direction=='to'}}>Na kampus</option><option value="from" {{'selected' if direction=='from'}}>Z kampusu</option></select></label><label>Preferovaný čas odchodu{{tpick('time',search_time,True)}}</label><label>Časová tolerancia<select name="window">{% for w in ['15','30','60','120'] %}<option value="{{w}}" {{'selected' if window==w}}>± {{w}} min</option>{% endfor %}</select></label><label>Lokalita<select name="area"><option value="">Všetky</option>{% for a in areas %}<option {{'selected' if a==area_filter}}>{{a}}</option>{% endfor %}</select></label><label>Zobrazenie<select name="demo"><option value="1" {{'selected' if demo=='1'}}>Všetky vrátane ukážkových</option><option value="0" {{'selected' if demo=='0'}}>Len skutočné jazdy</option></select></label></div><button>Vyhľadať</button> <a href="/?tab=rides">Zrušiť filtre</a></form>{% endif %}
<p>{{rides|length}} dostupných ponúk podľa filtrov. Ukážkové jazdy sú fiktívne a slúžia len na testovanie.</p>{% if not rides and alternatives %}<h2>Alternatívne jazdy mimo filtrov</h2><p>Skús iný čas alebo lokalitu.</p>{% endif %}
<div class="grid">{% for r in (rides if rides else alternatives) %}<article id="ride-{{r.id}}" {% if selected_ride is not none or r.match %}style="border:2px solid #08796d"{% endif %}><small class="muted">{{r.note}}</small><h2>{{r.area}} → {{'TUKE' if r.direction=='to' else 'z TUKE'}}</h2>{% if r.own %}<span class="badge">Tvoja jazda</span>{% endif %}{% if r.demo %}<span class="badge demo">UKÁŽKOVÁ JAZDA</span>{% endif %}{% if r.tuke %}<span class="badge">TUKE e-mail ✓</span>{% endif %}
<p>{{r.name}} · {{r.car}} · {% if r.rating %}★ {{r.rating[0]}} ({{r.rating[1]}}){% else %}<span class="muted">bez hodnotenia</span>{% endif %}</p><div class="pick">📍 {{r.pickup}}<br>🕒 {{r.day}} · odchod {{r.departure}} · príchod {{r.arrival}}</div><p>{{r.seats-r.occupied}} voľné miesta · {{'%.2f'|format(r.price/100)}} € / osoba / jazda</p>{{mapbox(r)}}
{% if r.demo %}<p class="muted">Fiktívna jazda – rezervácia aj odpovede sú simulované.</p>{% if r.seats>r.occupied %}{{btn('book',r.id,'Vyskúšať rezerváciu','/?tab=bookings')}}{% endif %}{% elif r.own %}<p><a href="/?tab=offer&edit={{r.id}}">Upraviť vlastnú jazdu</a></p>{% elif r.seats>r.occupied %}{{btn('book',r.id,'Požiadať o miesto','/?tab=bookings')}}{% endif %}</article>{% else %}<p>{% if selected_ride is not none %}Vybraná jazda už nie je dostupná. <a href="/?tab=rides">Zobraziť ostatné jazdy</a>.{% else %}Na tento deň zatiaľ nie sú ponuky. Skús zrušiť filtre alebo povoliť ukážkové jazdy.{% endif %}</p>{% endfor %}</div>{% endif %}{% endif %}'''+FOOT

HELP_T=HEAD+'''<h1>Ako to funguje</h1><div class="grid"><article><h3>Pre spolujazdca</h3><ol><li>Zaregistruj sa a vyber lokalitu.</li><li>V časti <b>Rozvrh</b> zadaj predmety.</li><li>V <b>Nájsť jazdu</b> sú odporúčané jazdy zoradené ako prvé.</li><li>Klikni <b>Požiadať o miesto</b> – vodič žiadosť potvrdí.</li><li>V <b>Rezerváciách</b> vidíš miesto, čas a trasu; detaily doladíš v chate.</li></ol></article><article><h3>Pre vodiča</h3><ol><li>V <b>Ponúknuť jazdu</b> zadaj dátum, smer, presné miesto nástupu a časy.</li><li>Nastav počet miest a príspevok na palivo.</li><li>Žiadosti potvrdíš alebo zamietneš v <b>Rezerváciách</b>.</li><li>Po jazde sa môžete navzájom ohodnotiť.</li></ol></article></div>
<h2>Časté otázky</h2>
<article><b>Príspevok na palivo – je jednorazový alebo za každú jazdu?</b><p>Za <b>jednu osobu a jednu jazdu</b> (jeden smer). Ide len o delenie nákladov, maximum je 10 €. Platí sa priamo vodičovi (hotovosť alebo prevod) – aplikácia v pilote platby nespracúva.</p></article>
<article><b>Kde a kedy ma vodič vyzdvihne?</b><p>Každá jazda má <b>presné verejné miesto nástupu</b> a <b>čas odchodu</b>. Po rezervácii ich uvidíš v Rezerváciách spolu s mapou a odkazom na trasu v Google Maps. Detaily potvrdíte v chate.</p></article>
<article><b>Ako sa s vodičom skontaktujem?</b><p>Cez <b>súkromný chat</b> k rezervácii (Správy). Telefónne číslo ani e-mail sa automaticky nezdieľajú.</p></article>
<article><b>Ako viem, že ide o študenta?</b><p>Účty registrované so študentským e-mailom <b>@student.tuke.sk / @tuke.sk</b> majú označenie „TUKE e-mail ✓“. V ostrej prevádzke plánujeme overenie potvrdzovacím e-mailom a prihlásenie cez univerzitný účet (MAIS/ISIC).</p></article>
<article><b>Je to bezpečné?</b><p>Odporúčame nástup len na verejných miestach, chat v aplikácii a hodnotenie po jazde. Jazdu môžeš kedykoľvek zrušiť. Pilot nie je oficiálnou službou TUKE.</p></article>
<article><b>Čo sú ukážkové jazdy?</b><p>Fiktívne jazdy označené „UKÁŽKOVÁ JAZDA“, na ktorých si môžeš bez rizika vyskúšať rezerváciu a chat. Vo vyhľadávaní ich môžeš skryť.</p></article>
<p><a class="btn" href="/">Späť do aplikácie</a> <a class="btn" href="/sus">Vyplniť dotazník SUS</a></p>'''+FOOT

SUS_T=HEAD+'''<h1>Dotazník použiteľnosti (SUS)</h1><p>Ďakujeme, že si vyskúšal(a) TUKE RideSync. Ohodnoť 10 výrokov na škále <b>1 = vôbec nesúhlasím</b> … <b>5 = úplne súhlasím</b>. Trvá to asi 2 minúty a je anonymný.</p>
<form class="panel" method="post"><input type="hidden" name="csrf" value="{{session.csrf}}"><label>Ako si aplikáciu testoval(a)?<select name="role"><option>Ako spolujazdec</option><option>Ako vodič</option><option>Obe roly</option></select></label>
{% for x in q %}{% set i=loop.index %}<fieldset style="border:0;border-top:1px solid #dce5ec;padding:12px 0;margin:0"><legend style="font-weight:600;padding:0">{{i}}. {{x}}</legend><div class="likert"><span class="muted">nesúhlasím</span>{% for v in range(1,6) %}<label><input type="radio" name="q{{i}}" value="{{v}}" required> {{v}}</label>{% endfor %}<span class="muted">súhlasím</span></div></fieldset>{% endfor %}
<label>Komentár (nepovinné)<textarea name="comment" rows="3" placeholder="Čo ťa zaujalo alebo potešilo/frustrovalo?"></textarea></label><button>Odoslať</button></form>'''+FOOT
SUS_DONE=HEAD+'''<h1>Ďakujeme!</h1><article><p>Tvoje SUS skóre pre TUKE RideSync:</p><p class="big">{{'%.1f'|format(score)}} / 100</p><p>Hodnotenie: {{grade}} (priemer SUS v praxi je 68).</p></article><p><a class="btn" href="/">Späť do aplikácie</a></p>'''+FOOT
SUS_R=HEAD+'''<h1>Výsledky SUS</h1>{% if st.n %}<article><p>Počet respondentov: <b>{{st.n}}</b></p><p class="big">{{st.mean}}</p><p>Priemerné SUS skóre · medián {{st.median}} · min {{st.mn}} · max {{st.mx}} · {{grade}}</p><p><a class="btn" href="/sus/export.csv">Stiahnuť CSV</a></p></article>
<h2>Priemer odpovedí po výrokoch (1–5)</h2><table><tr><th>#</th><th>Výrok</th><th>Priemer</th></tr>{% for x in q %}<tr><td>{{loop.index}}</td><td>{{x}}</td><td>{{per[loop.index0]}}</td></tr>{% endfor %}</table>
<h2>Jednotlivé odpovede</h2><table><tr><th>#</th><th>Dátum</th><th>Rola</th><th>Odpovede Q1–Q10</th><th>SUS</th></tr>{% for r in rs %}<tr><td>{{r.id}}</td><td>{{r.created}}</td><td>{{r.role}}</td><td>{{r.answers}}</td><td>{{r.score}}</td></tr>{% endfor %}</table>{% else %}<p>Zatiaľ žiadne odpovede. Pošli testerom odkaz <b>/sus</b>.</p>{% endif %}'''+FOOT

if __name__=='__main__':app.run(host='0.0.0.0',port=int(os.environ.get('PORT',5000)))
