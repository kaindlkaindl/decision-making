# Technisch Verslag: Pacman Capture The Flag

**Vak:** Decision Making, Minor Autonome Systemen HvA / UvA  
**Opdracht:** DM-E Rapport  
**Team:** Team ApexPredators (V2)  
**Auteur:** Matin  
**Mede-auteur van de code:** Gabriel  
**Datum:** 1 december 2026  
**Python-versie:** >= 3.14

---

## 1. Probleemdefinitie

Bij Pacman Capture The Flag spelen twee teams van twee agents tegen elkaar op een doolhof (DeNero & Klein, 2014). Rood speelt links en blauw speelt rechts. Op de eigen helft is een agent een geest die verdedigt. Zodra hij naar de andere helft loopt, wordt hij een Pacman die stippen eet. Een potje duurt maximaal 1200 zetten (300 beurten per agent). Het stopt eerder als een team bijna alle stippen van de tegenstander (op 2 na) heeft binnengehaald.

Het is een competitief, gedeeltelijk waarneembaar multi-agentprobleem met vier agents (Russell & Norvig, 2020). Dat levert vier kernproblemen op:

1. **Beperkt zicht (Fog of War):** Een tegenstander zien we alleen exact binnen 5 Manhattan-stappen van een van onze agents (`SIGHT = 5`). Verder weg ontvangen we alleen een afstandsmeting met uniforme ruis van `-6` tot `+6` stappen (DeNero & Klein, 2014).
2. **Pas punten bij thuiskomst:** Gegeten stippen (`numCarrying`) tellen pas mee zodra Pacman terug is op de eigen helft. Wordt hij eerder gepakt, dan verliest hij alle gedragen stippen. Het vangen van een tegenstander levert geen directe punten op, maar stuurt hem terug naar zijn startplek.
3. **Doolhof en capsules:** In doodlopende gangen kan een agent klemgezet worden. Een krachtcapsule maakt de geesten van de tegenstander 40 beurten lang bang (`scaredTimer = 40`). Een bange geest die Pacman aanraakt, wordt teruggestuurd naar zijn startpositie.
4. **Tijdslimiet:** Elke zet mag maximaal 1 seconde duren op de Raspberry Pi (en > 3,0 seconden op één zet leidt direct tot verlies). De opstart in `registerInitialState` mag maximaal 15 seconden duren (Hogeschool van Amsterdam & Universiteit van Amsterdam, 2026).

---

## 2. Keuze van de methode

We hebben de technieken uit de lesmodules Search, Multi-Agent, Probabilistiek en Reinforcement Learning vergeleken:

| Methode | Voordeel | Nadeel | Keuze |
| :--- | :--- | :--- | :--- |
| **Multi-source BFS + Cul-de-sac Pruning** | Exacte kortste afstanden (`O(V + E)`) vanaf meerdere doelen tegelijk en vooraf berekende doodlopende gangen. | Heeft geen gewogen stapkosten; gevaarlijke vakjes worden daarom als blokkade meegegeven. | **Gekozen** |
| **Beam Search (voedselroutes)** | Plant een efficiënt rondje langs maximaal 4 stippen inclusief terugweg naar de grens. | Beperkte breedte (`BEAM_WIDTH = 5`) kan een theoretisch optimum overslaan, maar blijft supersnel. | **Gekozen (V2)** |
| **Bayesiaanse filtering** | Schat posities van onzichtbare tegenstanders uit sonarmetingen, zichtlijnen en verdwenen stippen. | Bewegingsmodel blijft een benadering zolang een vijand buiten zicht loopt. | **Gekozen** |
| **Lokale 2-ply Minimax + ontsnappings-BFS** | Simuleert nabije geesten (`<= 4` stappen) en garandeert dat thuis of een capsule bereikbaar blijft. | Kijkt maar 2 ply vooruit op nabije zichtbare spoken. | **Gekozen** |
| **A* met vaste rolverdeling (`VanguardTeamV2`)** | Snel en plant veilige omwegen rond zichtbare geesten (`f(n) = g(n) + h(n)`). | Mist Bayesiaanse lokalisatie in de mist, dynamische `SUPPORT_ATTACK` en meerstaps voedselroutes. | Iteratie 2 (vervangen) |
| **Volledige Minimax / Expectimax** | Anticipeert op langere reeksen tegenzetten. | Met 4 agents en verborgen posities groeit de zoekboom te snel. | Niet gekozen |
| **MDP / Q-learning** | Leert zelf een beleid uit beloningen. | De toestandsruimte is te groot en verandert per doolhoflayout. | Niet gekozen |
| **Losse lineaire heuristiek (`heuristicTeam`)** | Snel en eenvoudig via gewichten. | Mist tunnelveiligheid en toestandsschatting in de mist. | Iteratie 1 (sparringpartner) |

### Waarom de overstap naar de hybride architectuur van `ApexPredators` (V2)?

In Iteratie 2 (`VanguardTeamV2`) gebruikten we een vaste aanvaller en vaste verdediger met A*-padplanning (Hart et al., 1968) naar telkens één losse stip. Uit testwedstrijden bleken vier verbeterpunten: (1) de verdediger stond stil bij de grens terwijl de eigen helft al volledig veilig was, (2) buiten 5 stappen wisten we niets van vijanden zolang er geen stip verdween, (3) losse A*-strafkosten voorkwamen niet altijd dat twee verdedigers samen een vluchtroute afsneden, en (4) één losse dichtstbijzijnde stip kiezen leidde soms tot onhandige omwegen bij het terugbrengen. In ons eindproduct **`ApexTeam_v2.py`** (`eindopdracht/ApexTeam_v2.py`) combineren we daarom `MazeAnalyzer`, `BeliefTracker`, `TeamBlackboard`, `can_escape`, `two_ply_safety` en `beam_food_target` (Russell & Norvig, 2020).

---

## 3. Uitleg van de code

De hoofdcode staat in `eindopdracht/ApexTeam_v2.py` (en identiek in `eindopdracht/myTeam.py` voor de standaard testrunner). Het bestand bestaat uit vier hoofdonderdelen: `MazeAnalyzer`, `BeliefTracker`, `TeamBlackboard` en `ApexBaseAgent` (waarvan `OffensiveAgent` en `DefensiveAgent` erven).

### 3.1 Doolhofanalyse en doodlopende gangen (`MazeAnalyzer`)

Bij het opstarten bouwt `MazeAnalyzer` de graaf van vrije vakjes (`cells`) en directe buren (`nbrs`). Daarna knipt `_prune()` iteratief alle vakjes met graad `<= 1` weg tot aan de eerste splitsing op de hoofdroute. Voor elk vakje `c` in zo'n doodlopende gang bewaren we de toegangspoort (`gate[c]`) en de diepte in stappen tot die poort (`depth[c]`).

Voor afstandsvelden gebruikt het team `bfs(starts, blocked, max_dist)`. Door meerdere doelen tegelijk op afstand `0` in een FIFO-wachtrij (`deque`) te starten, berekent één zoekactie voor elk vrij vakje `s` de exacte kortste afstand `D(s) = min_{p in starts} d(s, p)`, waarbij direct dodelijke vakjes (`blocked`) worden overgeslagen.

### 3.2 Bayesiaanse toestandsschatting (`BeliefTracker`)

Voor elke tegenstander buiten zichtbereik (`manhattanDistance > 5`) houdt `BeliefTracker` een discrete kansverdeling `B_t(s)` bij:

1. **Tijdspropagatie (`elapse`):** Voor elke mogelijke positie `s'` blijft een klein deel van de kansmassa staan (`stay = B_{t-1}(s') / (|nbrs(s')| + 1) * 0.25`) en wordt het restant gelijkmatig verdeeld over de legale buren `nbrs(s')`.
2. **Observatie-update (`observe`):** Is de vijand zichtbaar, dan zetten we `B_t(s) = 1.0` op diens exacte positie. Anders filteren we eerst alle onmogelijke vakjes weg: vakjes op de verkeerde speelhelft (bekend via `isPacman`) en vakjes binnen Manhattan-afstand `<= 5` van onze eigen twee agents. Voor de overige vakjes passen we de Bayesiaanse meetupdate toe met de sonarmeting `z_t`:

```text
B_t(s) = eta * P(z_t | s) * sum_{s'} P(s | s') * B_{t-1}(s')
P(z_t | s) = 1 / 13   als |manhattan(my_pos, s) - z_t| <= 6, anders 0
```

In de code levert `gameState.getDistanceProb(...)` deze uniforme kans `1/13` (met randcorrectie rond `0`) en normaliseert `eta = 1 / sum(filtered)` de verdeling terug naar som `1.0`. `best()` geeft het vakje met de hoogste waarschijnlijkheid terug.

### 3.3 Gedeeld geheugen en dynamische rollen (`TeamBlackboard`)

Beide agents delen hetzelfde `TeamBlackboard`:
- **Grens en patrouilledekking:** Bepaalt alle actieve grensovergangen (`border_crossings`), de afstand naar huis (`dist_to_home`) en patrouilleplekken (`patrol_spots`, 1 t/m 5 stappen achter de grens en buiten doodlopende gangen). Voor elk patrouillepunt wordt `max_border_dist` berekend: de afstand tot de verste grensovergang, zodat de verdediger centraal alle ingangen afdekt.
- **Respawn- en voedseldetectie:** Als een vijandige Pacman plotseling geen Pacman meer is zonder dat `numReturned` stijgt, weten we dat hij opgegeten is en zetten we zijn belief direct op zijn startpositie (`set_point(start)`). Verdwijnt er een stip op onze helft en weten we welke vijandige Pacman at, dan zetten we zijn kansverdeling direct op het verdwenen voedselvakje.
- **Rolwisseling (`_update_role_swap` en `get_role`):** Agents wisselen van aanvals-/verdedigingsrol wanneer hun positie op het bord dat sneller maakt. Zodra er geen indringer op onze helft is en aan een veiligheidsvoorwaarde is voldaan (bijv. vijand net dood, beide vijanden `>= 11` stappen van de grens, tegenstanders bang, of nog `<= 5` stippen over), schakelt de tweede agent over naar `SUPPORT_ATTACK`.

### 3.4 Besluitvorming, Beam Search, tunnelformule en 2-ply Minimax (`ApexBaseAgent`)

- **Aanvaller (`attack`):**
  - **Beam Search (`beam_food_target`):** Zodra geen actief spook binnen 7 stappen staat (`min_ghost_dist > 7`), plant Beam Search tot `BEAM_DEPTH = 4` voedseldoelen vooruit. Per stap breidt hij maximaal `BEAM_CANDIDATES = 6` dichtstbijzijnde veilige stippen uit en houdt hij de `BEAM_WIDTH = 5` beste deelroutes `r` bij volgens de waardering:

```text
V(r) = N_food / (1 + d_route + d_home)
```

    Hierin is `N_food` het aantal stippen in de reeks, `d_route` de totale loopafstand langs die stippen en `d_home` de afstand vanaf de laatste stip terug naar onze grens. Dit beperkt het aantal uitbreidingen tot hoogstens `6 + 3 * 5 * 6 = 96` per beurt en stuurt Pacman met gewicht `BEAM_WEIGHT = 35` naar de eerste stip van het efficiëntste rondje.
  - **Ontsnappingscheck (`can_escape`):** Controleert met BFS vanuit kandidaatvakje `nxt` of onze eigen helft of een capsule bereikbaar is via vakjes waar wij strikt eerder aankomen dan elk zichtbaar spook (`nk + 1 < g_arr`).
  - **2-ply Minimax (`two_ply_safety`):** Zodra een actief spook binnen 4 stappen staat, zetten alle nabije spoken in gedachten hun beste stap richting `nxt` (`worst_ghosts`). Alleen als er daarna voor Pacman nog een vervolgstap `n2 -> n3` bestaat die op afstand `> 1` blijft van **alle** spoken in `worst_ghosts` (`FIX_MULTI_GHOST = True`), is de zet veilig; anders volgt een straf (`-50000` bij directe botsing, `-150` bij insluiting).
  - **Tunnel-veiligheidsformule (`is_safe_tunnel_food`):** Een stip `f` in een doodlopende gang met poort `gate(f)` en diepte `depth(f)` wordt alleen als veilig doel meegenomen als Pacman de stip kan pakken én weer buiten de poort staat voordat het dichtstbijzijnde spook `g` de poort bereikt:

```text
d(pacman, f) + depth(f) + 1 < min_{g} d(g, gate(f)) + margin
```

  - **Flankeren (`flank_target`):** Blijft Pacman zonder buit bij een bewaakte grens hangen (`>= 8` zetten op `<= 3` vakjes), dan kiest hij de grensovergang `b` die `2 * min_g d(b, g) - min(d(me, b), 12)` maximaliseert (`FIX_FLANK = True`): veilig ver van het spook, maar bij gelijk risico zo dicht mogelijk bij hemzelf.

- **Verdediger (`defend`):**
  - Jaagt op zichtbare indringers, schermt verdedigde capsules af en snijdt indringers in een doodlopende gang af door direct naar `gate[inv_pos]` te lopen als hij daar op tijd kan zijn.
  - Is de verdediger zelf bang (`scaredTimer > 0`), dan houdt hij een buffer van 2 tot 3 stappen aan (`desired = 2` of `3`, met `-60000` bij afstand `<= 1`) om niet opgegeten te worden.

---

## 4. Resultaten

Alle tests zijn gedraaid op ons eindproduct `ApexTeam_v2.py` met Python 3.14.3 en `benchmark.py --swap -c`. Elk team speelt per kaart even vaak rood als blauw. Crashes en timeouts worden meegeteld.

### 4.1 `ApexTeam_v2` op de vijf hoofdkaarten tegen `baselineTeam`

| Kaart | Potjes | W - L - G | Winst | Gem. score | Min / Max | Max. starttijd | Gem. tijd / zet | Max. tijd / zet |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `defaultCapture` | 20 | 20 - 0 - 0 | 100,0% | +17,50 | +13 / +18 | 153,5 ms | 0,98 ms | 11,08 ms |
| `alleyCapture` | 20 | 20 - 0 - 0 | 100,0% | +9,95 | +3 / +11 | 74,1 ms | 0,67 ms | 2,11 ms |
| `officeCapture` | 20 | 20 - 0 - 0 | 100,0% | +76,80 | +57 / +99 | 289,6 ms | 1,77 ms | 20,03 ms |
| `distantCapture` | 20 | 20 - 0 - 0 | 100,0% | +18,95 | +16 / +20 | 130,5 ms | 1,22 ms | 24,62 ms |
| `bloxCapture` | 20 | 20 - 0 - 0 | 100,0% | +35,40 | +33 / +39 | 94,6 ms | 0,76 ms | 5,07 ms |

W staat voor winst, L voor verlies en G voor gelijkspel.

### 4.2 Vergelijking van de ontwikkeliteraties en onderlinge wedstrijden

`FIXED_20` bevat alle 20 vaste kaarten met voedselstippen (de lege testkaart `testCapture` bevat 0 stippen en is apart toegelicht in sectie 4.4). `RANDOM` test op willekeurig gegenereerde kaarten.

| Iteratie / Wedstrijd | Kaarten | Potjes | W - L - G | Winst | Gem. score | Gem. zetten | Crashes / Timeouts |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Iteratie 1: `heuristicTeam` tegen `baselineTeam` | `FIXED_20` | 40 | 28 - 4 - 8 | 70,0% | +15,80 | 1115,7 | 0 / 0 |
| Iteratie 2: `VanguardTeamV2` tegen `baselineTeam` | `FIXED_20` | 200 | 194 - 1 - 5 | 97,0% | +17,71 | 1096,2 | 0 / 0 |
| Iteratie 3a: `ApexPredators` (zonder Beam Search) tegen `baselineTeam` | `FIXED_20` | 200 | 196 - 4 - 0 | 98,0% | +31,75 | 994,0 | 0 / 0 |
| **Iteratie 3b (Eindproduct): `ApexPredators` V2 tegen `baselineTeam`** | **`FIXED_20`** | **200** | **197 - 3 - 0** | **98,5%** | **+32,80** | **945,3** | **0 / 0** |
| **Iteratie 3b (Eindproduct): `ApexPredators` V2 tegen `baselineTeam`** | **`RANDOM`** | **200** | **200 - 0 - 0** | **100,0%** | **+25,14** | **1033,9** | **0 / 0** |
| **Iteratie 3b: `ApexPredators` V2 tegen `heuristicTeam`** | **`FIXED_20`** | **40** | **25 - 7 - 8** | **62,5%** | **+7,20** | **1154,8** | **0 / 0** |
| **Iteratie 3b: `ApexPredators` V2 tegen `heuristicTeam`** | **`RANDOM`** | **40** | **35 - 0 - 5** | **87,5%** | **+12,40** | **1172,3** | **0 / 0** |
| **Iteratie 3b: `ApexPredators` V2 tegen `VanguardTeamV2`** | **`FIXED_20`** | **40** | **29 - 5 - 6** | **72,5%** | **+11,82** | **1094,1** | **0 / 0** |
| **Iteratie 3b: `ApexPredators` V2 tegen `VanguardTeamV2`** | **`RANDOM`** | **40** | **36 - 3 - 1** | **90,0%** | **+10,15** | **1153,0** | **0 / 0** |
| **Iteratie 3b vs 3a: Met Beam Search tegen zonder Beam Search** | **`FIXED_20`** | **100** | **44 - 25 - 31** | **44,0% (63,8% excl. G)** | **+1,29** | **1183,3** | **0 / 0** |

### 4.3 Wat we zien

![Benchmarkresultaten ApexPredators](screenshots/benchmark_results_chart.png)
*Figuur 1: Gemiddeld scoreverschil op de vijf hoofdkaarten (links) en de winst/gelijk/verlies-verdeling over `FIXED_20` en `RANDOM` (rechts).*

De opstart duurt hooguit `289,6 ms` (`officeCapture`), ver onder de limiet van 15 seconden. Zelfs met Beam Search duurt een zet gemiddeld slechts `0,67` tot `1,77 ms`, met een piek van `24,62 ms` over alle 100 hoofdkaart-potjes (ruim 40x onder de limiet van `1000 ms`). Over meer dan 1000 gedraaide testpotjes traden **0 crashes en 0 timeouts** op.

Op alle vijf hoofdkaarten én over alle **200 `RANDOM`-potjes** behaalt `ApexPredators` V2 **100,0% winst** tegen `baselineTeam` (`200 - 0 - 0`, min `+8`, max `+29`). Op `RANDOM` tegen `heuristicTeam` verliest het team geen enkel potje (`35 - 0 - 5`, `87,5%` winst), en tegen `VanguardTeamV2` wint het **90,0%** op `RANDOM`. Ook rechtstreeks tegen onze eigen versie zonder Beam Search wint V2 duidelijk (`44` winst tegenover `25` verlies op `FIXED_20`, en op `defaultCapture` zelfs `24 - 9 - 7`).

### 4.4 Foutanalyse: de enige 3 verliezen op `FIXED_20` en `testCapture`

Wanneer we alle 21 layoutbestanden afzonderlijk analyseren, blijken twee specifieke kaartstructuren verantwoordelijk voor alle afwijkingen van 100%:

1. **De lege kaart `testCapture.lay`:** Dit testbestand bevat enkel muren, startposities en één capsule, maar **0 voedselstippen**. Elk potje op deze kaart eindigt daardoor wiskundig onvermijdelijk in `0 - 0` (daarom gebruiken we `FIXED_20` voor echte speelkaarten).
2. **Kluiskaarten `theVaultCapture` en `theVaultEscapeCapture` (de enige 3 verliezen op `FIXED_20`, 98,5% winst):** Op **18 van de 20** echte kaarten behaalt `ApexPredators` V2 **100,0% winst**. Alleen op de twee Vault-kaarten liggen alle ~30 stippen én de krachtcapsule samen opgesloten in één compacte kamer (`3 x 10` vakjes). Als de deels willekeurige aanvaller van `baselineTeam` bij toeval precies naar die capsule loopt (`scaredTimer = 40`) terwijl onze eigen aanvaller net door een spook in de smalle kluishals wordt onderschept, kan `baselineTeam` gedurende die 40 bange beurten in één rit `27+` stippen oprapen en via de eenrichtings-ontsnappingsgang direct winnen.

---

## 5. Analyse van het gedrag

De prestaties komen direct voort uit het samenspel van de modules in `myTeam.py`:

1. **Dubbele druk via `SUPPORT_ATTACK` en capsules:** Zodra de eigen helft veilig is of de vijandelijke spoken bang zijn door een capsule, vallen beide agents van `ApexPredators` gecoördineerd aan en verdelen ze het bord via `candidate_food`. In figuur 2 op `defaultCapture` (`TIME: 940`) zijn beide blauwe geesten wit (`scared`) nadat de capsule is gepakt; het rode traject ruimt de bovenhelft op terwijl het oranje traject onderin via Beam Search een cluster stippen pakt.
2. **Afsnijden en diepe routes op open kaarten:** Op `bloxCapture` (figuur 3, `TIME: 900`, `SCORE: 14`) laat het oranje traject zien hoe de verdediger een blauwe indringer bovenin op eigen helft onderschept, terwijl het rode traject onderlangs diep rechtsonder een reeks stippen verzamelt.
3. **Beam Search + tunnelveiligheid in diepe kamers:** Op `officeCapture` (figuur 4, `TIME: 920`, `SCORE: 15`) laat het oranje traject bovenin precies zien hoe `beam_food_target()` een strak vierkantje langs vier stippen in de bovenste kantoorruimte plant en weer richting de kameruitgang beweegt voordat de naderende blauwe geest de gang kan afsluiten (`can_escape` en `two_ply_safety`). Dit verklaart de enorme stijging naar `+76,80` gemiddeld op `officeCapture`.
4. **Veilig schaduwen bij capsule-gevaar:** Wanneer een tegenstander op reguliere kaarten een capsule eet (`scaredTimer > 0`), valt de verdediger niet blind aan maar houdt hij `2` tot `3` stappen afstand om direct na afloop van de timer toe te slaan.

---

## 6. Testruns

We hebben vier ontwikkelstappen getest en bewaard in `eindopdracht/` en `eindopdracht/agents/`:

1. `agents/heuristicTeam.py`: iteratie 1 met lineaire gewichten (sparringpartner).
2. `agents/VanguardTeamV2.py`: iteratie 2 met rolgescheiden A* en doodlopende gangen.
3. `agents/ApexPredators.py`: iteratie 3a (V1) met `MazeAnalyzer`, `BeliefTracker`, `TeamBlackboard`, `can_escape` en `two_ply_safety`.
4. `ApexTeam_v2.py` (en kopie `myTeam.py`): iteratie 3b (**eindproduct**) met toevoeging van `beam_food_target()`, gecorrigeerde flankering (`FIX_FLANK`) en multi-spook veiligheid (`FIX_MULTI_GHOST`).

### 6.1 Echte GUI-screenshots met 15-staps traject-overlay

De onderstaande beelden zijn vastgelegd uit de echte wedstrijd-GUI (`captureGraphicsDisplay`), aangevuld met een traject-overlay van de laatste 15 stappen (rood/oranje voor `ApexPredators`, lichtblauw voor `baselineTeam`).

![Testrun 1 op defaultCapture](screenshots/run1_apexpredators_defaultCapture.png)
*Figuur 2: `ApexPredators` V2 (rood/oranje pad) tegen `baselineTeam` (lichtblauw pad) op `defaultCapture` bij `TIME: 940` en `SCORE: 0`. Na het pakken van de capsule zijn beide blauwe geesten kwetsbaar (wit) en verdelen beide rode Pacmans boven- en onderkant van het bord (`SUPPORT_ATTACK`).*

![Testrun 2 op bloxCapture](screenshots/run2_apexpredators_bloxCapture.png)
*Figuur 3: `ApexPredators` V2 (rood/oranje pad) tegen `baselineTeam` (lichtblauw pad) op `bloxCapture` bij `TIME: 900` en `SCORE: 14`. De oranje verdediger onderschept bovenin de blauwe indringer, terwijl het rode traject onderlangs diep de blauwe helft intrekt.*

![Testrun 3 op officeCapture](screenshots/run3_apexpredators_officeCapture.png)
*Figuur 4: `ApexPredators` V2 (rood/oranje pad) tegen `baselineTeam` (lichtblauw pad) op `officeCapture` bij `TIME: 920` en `SCORE: 15`. Het oranje traject toont een compacte Beam Search-lus in de bovenste kamer terwijl de blauwe geest via de middengang nadert.*

---

## 7. Bronnen

- DeNero, J., & Klein, D., 2014. *The Pac-Man Projects: Multi-Agent Capture the Flag*. University of California, Berkeley. https://inst.eecs.berkeley.edu/~cs188/
- Hart, P. E., Nilsson, N. J., & Raphael, B., 1968. A formal basis for the heuristic determination of minimum cost paths. *IEEE Transactions on Systems Science and Cybernetics*, 4, 100–107. https://doi.org/10.1109/TSSC.1968.300136
- Hogeschool van Amsterdam & Universiteit van Amsterdam, 2026. *Decision Making: Contest handleiding en Pacman Capture The Flag template*. Minor Autonome Systemen.
- Russell, S., & Norvig, P., 2020. *Artificial Intelligence: A Modern Approach* (4e ed.). Pearson.
