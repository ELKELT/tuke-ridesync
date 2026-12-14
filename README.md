# TUKE RideSync MVP
Python 3.10+; otvor priečinok vo VS Code. V termináli: `python -m pip install -r requirements.txt`, potom `python app.py`. Otvor http://localhost:5000. Zaregistruj dva účty a vyskúšaj ponuku, rezerváciu, potvrdenie a správy. SQLite je spoločná databáza na serveri, nie localStorage.

Verejné nasadenie: Python hosting s trvalým diskom (napr. Render s persistent disk). Build: `pip install -r requirements.txt`; start: `gunicorn app:app`. Nastav DATABASE_PATH na súbor na trvalom disku, SECRET_KEY na dlhý náhodný tajný reťazec a HTTPS=1. Netlify Drop samotný tento Python backend nespustí. Pred verejným pilotom doplň overovanie e-mailu/TUKE, obnovu hesla, ochranu proti zneužitiu, zásady súkromia a zálohy. Nepoužívaj skutočné citlivé údaje počas testovania.

Rozvrh je manuálny, týždenný. Odporúčanie: rovnaká lokalita (presná zhoda textu) a príchod najviac 60 min pred prvou hodinou alebo odchod do 60 min po poslednej. Ostatné jazdy sú označené. Mapové API, platby a push notifikácie nie sú integrované; upozornenie je počet čakajúcich rezervácií pri načítaní stránky. Úprava/zmazanie jazdy s aktívnymi rezerváciami je blokovaná.

## Správy
Po vytvorení rezervácie otvorte Správy a vyberte konverzáciu. Nové správy sa načítavajú každé 3 sekundy. Existujúca databáza sa automaticky doplní o tabuľku chat_reads.


Nové: vyhľadávanie predvolene zobrazuje všetky budúce jazdy v oboch smeroch, vrátane vlastných. Po vytvorení jazdy sa otvorí jej dátum a smer. Vlastnú jazdu nemožno rezervovať.

## Test spolujazdca
Prihlás sa, vyber UKÁŽKOVÚ JAZDU a klikni Vyskúšať rezerváciu. Rezervácia sa automaticky potvrdí a otvorí chat. DEMO vodič automaticky odpovie na každú správu. Nejde o skutočnú jazdu. Pri reálnych jazdách musí rezerváciu potvrdiť vodič a správy píšu skutoční používatelia. Zrušenie rezervácie uvoľní miesto.

## Odporúčania podľa rozvrhu
Po pridaní predmetu sa v rozvrhu zobrazia vhodné jazdy a v sekcii Nájsť jazdu sú zoradené ako prvé. Zhoda lokality je textová, tolerancia 0–60 minút, ideál 15 minút.

## CHANGELOG – MVP v3 (14. 12. 2026, podľa spätnej väzby testerov)
- **Čas bez „hodiniek“:** čas sa vyberá z rozbaľovacích zoznamov (hodina, minúty po 5); koniec predmetu sa automaticky nastaví na +90 min.
- **Lokality zo zoznamu** (KVP, Terasa, Centrum, Ťahanovce, Nad jazerom, Furča, Juh, Prešov, Iná) – odporúčania už nezlyhajú na rozdiele „KVP“ vs. „Sídlisko KVP“. Starší účet s inou lokalitou dostane výzvu na výber.
- **Presné miesto nástupu** s návrhmi; ukážkové jazdy majú konkrétne miesta (existujúce „Ukážkové miesto stretnutia“ sa pri štarte automaticky preklopia).
- **Mapa a trasa:** orientačná mapa (OpenStreetMap embed, bez API kľúča) a odkaz na trasu v Google Maps.
- **„Kde a kedy ťa vyzdvihne“** v rezerváciách aj v chate; automatická DEMO správa obsahuje miesto a čas.
- **Viac ukážkových jázd:** 8 vodičov z 8 lokalít, ranné aj spiatočné jazdy (len pracovné dni).
- **Overenie študenta:** označenie „TUKE e-mail ✓“ pre @student.tuke.sk / @tuke.sk. Premenná `REQUIRE_TUKE_EMAIL=1` povolí registráciu len s týmito doménami.
- **Vysvetlivky a FAQ:** pomocné texty pri poliach, stránka `/pomoc` (príspevok je za 1 osobu a 1 jazdu, platba mimo aplikácie, bezpečnosť, kontakt).
- **Hodnotenie po jazde** 1–5 ★ (priemer sa zobrazuje pri jazdách vodiča).
- **SUS dotazník:** `/sus` (bez prihlásenia), výsledky `/sus/vysledky`, export `/sus/export.csv`.

Nasadenie na Render: nahraď `app.py` (requirements sa nemenia). Databáza sa doplní automaticky (nové tabuľky `ratings`, `sus`). Odkaz pre testerov: `https://tuke-ridesync.onrender.com/sus`.
