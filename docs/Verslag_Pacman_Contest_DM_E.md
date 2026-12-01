# Technisch Verslag: Pacman Capture The Flag

**Vak:** Decision Making, Minor Autonome Systemen HvA / UvA  
**Opdracht:** DM-E Rapport  
**Team:** Team ApexPredators  
**Auteur:** Matin  
**Mede-auteur van de code:** Gabriel  
**Datum:** 1 december 2026  
**Python-versie:** >= 3.14

---

## 1. Probleemdefinitie

Bij Pacman Capture The Flag spelen twee teams van twee agents tegen elkaar op een doolhof. Rood speelt links en blauw speelt rechts. Op de eigen helft is een agent een geest die verdedigt. Zodra hij naar de andere helft loopt, wordt hij een Pacman die stippen eet. Een potje duurt maximaal 1200 zetten (300 beurten per agent). Het stopt eerder als een team bijna alle stippen van de tegenstander (op 2 na) heeft binnengehaald.

Het is een competitief, gedeeltelijk waarneembaar multi-agentprobleem met vier agents. Dat levert vier kernproblemen op:

1. **Beperkt zicht (Fog of War):** Een tegenstander zien we alleen exact binnen 5 Manhattan-stappen van een van onze agents (`SIGHT = 5`). Verder weg ontvangen we alleen een afstandsmeting met uniforme ruis van `-6` tot `+6` stappen.
2. **Pas punten bij thuiskomst:** Gegeten stippen (`numCarrying`) tellen pas mee zodra Pacman terug is op de eigen helft. Wordt hij eerder gepakt, dan verliest hij alle gedragen stippen. Het vangen van een tegenstander levert geen directe punten op, maar stuurt hem terug naar zijn startplek.
3. **Doolhof en capsules:** In doodlopende gangen kan een agent klemgezet worden. Een krachtcapsule maakt de geesten van de tegenstander 40 beurten lang bang (`scaredTimer = 40`). Een bange geest die Pacman aanraakt, wordt teruggestuurd naar zijn startpositie.
4. **Tijdslimiet:** Elke zet mag maximaal 1 seconde duren op de Raspberry Pi (en > 3,0 seconden op één zet leidt direct tot verlies). De opstart in `registerInitialState` mag maximaal 15 seconden duren.

---

## 2. Keuze van de methode

We hebben de technieken uit de lesmodules Search, Multi-Agent, Probabilistiek en Reinforcement Learning vergeleken:

| Methode | Voordeel | Nadeel | Keuze |
| :--- | :--- | :--- | :--- |
| **Multi-source BFS + Cul-de-sac Pruning** | Exacte kortste afstanden (`O(V + E)`) vanaf meerdere doelen tegelijk en vooraf berekende doodlopende gangen. | Heeft geen gewogen stapkosten; gevaarlijke vakjes worden daarom als blokkade meegegeven. | **Gekozen** |
| **Bayesiaanse filtering** | Schat posities van onzichtbare tegenstanders uit sonarmetingen, zichtlijnen en verdwenen stippen. | Bewegingsmodel blijft een benadering zolang een vijand buiten zicht loopt. | **Gekozen** |
| **Lokale 2-ply Minimax + ontsnappings-BFS** | Simuleert nabije geesten (`<= 4` stappen) en garandeert dat thuis of een capsule bereikbaar blijft. | Kijkt maar 2 ply vooruit op nabije zichtbare spoken. | **Gekozen** |
| **A* met vaste rolverdeling (`VanguardTeamV2`)** | Snel en plant veilige omwegen rond zichtbare geesten (`f(n) = g(n) + h(n)`). | Mist Bayesiaanse lokalisatie in de mist, dynamische `SUPPORT_ATTACK` en een 2-spook insluitingscheck. | Iteratie 2 (vervangen) |
| **Volledige Minimax / Expectimax** | Anticipeert op langere reeksen tegenzetten. | Met 4 agents en verborgen posities groeit de zoekboom te snel. | Niet gekozen |
| **MDP / Q-learning** | Leert zelf een beleid uit beloningen. | De toestandsruimte is te groot en verandert per doolhoflayout. | Niet gekozen |
| **Losse lineaire heuristiek (`heuristicTeam`)** | Snel en eenvoudig via gewichten. | Mist tunnelveiligheid en toestandsschatting in de mist. | Iteratie 1 (sparringpartner) |

### Waarom de overstap van Iteratie 2 (`VanguardTeamV2`) naar Iteratie 3 (`ApexPredators`)?

In Iteratie 2 (`VanguardTeamV2`) gebruikten we een vaste aanvaller en vaste verdediger met A*-padplanning. Uit testwedstrijden bleken drie beperkingen: (1) de verdediger stond stil bij de grens terwijl de eigen helft al volledig veilig was, (2) buiten 5 stappen wisten we niets van vijanden zolang er geen stip verdween, en (3) losse A*-strafkosten voorkwamen niet altijd dat twee verdedigers samen een vluchtroute afsneden. In **Team ApexPredators** (`eindopdracht/myTeam.py`) lossen we dit op door een eenmalige doolhofanalyse (`MazeAnalyzer`), een gedeeld geheugen met Bayesiaanse kansverdelingen (`TeamBlackboard` + `BeliefTracker`), dynamische rolwisseling (`ATTACK`, `DEFEND`, `SUPPORT_ATTACK`), een harde ontsnappingscheck (`can_escape`) en een lokale 2-ply Minimax-controle tegen alle nabije spoken (`two_ply_safety`) te combineren.

---

## 3. Uitleg van de code

De code staat in `eindopdracht/myTeam.py` (identiek aan `eindopdracht/ApexPredators.py`). Het bestand bestaat uit vier hoofdonderdelen: `MazeAnalyzer`, `BeliefTracker`, `TeamBlackboard` en `ApexBaseAgent` (waarvan `OffensiveAgent` en `DefensiveAgent` erven).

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

### 3.4 Besluitvorming, tunnelformule en 2-ply Minimax (`ApexBaseAgent`)

- **Aanvaller (`attack`):**
  - **Ontsnappingscheck (`can_escape`):** Controleert met BFS vanuit kandidaatvakje `nxt` of onze eigen helft of een capsule bereikbaar is via vakjes waar wij strikt eerder aankomen dan elk zichtbaar spook (`nk + 1 < g_arr`).
  - **2-ply Minimax (`two_ply_safety`):** Zodra een actief spook binnen 4 stappen staat, zetten alle nabije spoken in gedachten hun beste stap richting `nxt` (`worst_ghosts`). Alleen als er daarna voor Pacman nog een vervolgstap `n2 -> n3` bestaat die op afstand `> 1` blijft van **alle** spoken in `worst_ghosts` (`all(dist(n3, wg) > 1)`), is de zet veilig; anders volgt een straf (`-50000` bij directe botsing, `-150` bij insluiting).
  - **Tunnel-veiligheidsformule (`is_safe_tunnel_food`):** Een stip `f` in een doodlopende gang met poort `gate(f)` en diepte `depth(f)` wordt alleen als veilig doel meegenomen als Pacman de stip kan pakken én weer buiten de poort staat voordat het dichtstbijzijnde spook `g` de poort bereikt:

```text
d(pacman, f) + depth(f) + 1 < min_{g} d(g, gate(f)) + margin
```

  - **Flankeren (`flank_target`):** Blijft Pacman zonder buit bij een bewaakte grens hangen (`>= 8` zetten op `<= 3` vakjes), dan kiest hij de grensovergang `b` die `2 * min_g d(b, g) - min(d(me, b), 12)` maximaliseert: veilig ver van het spook, maar bij gelijk risico zo dicht mogelijk bij hemzelf.
  - **Score-evaluatie (`score_action`):** Thuisbrengen van buit krijgt `+22000 * carrying`, capsules `+8200` / `+2000`, veilige stippen `+1500` en dodelijke/ingesloten vakjes `-100000` / `-40000`.

- **Verdediger (`defend`):**
  - Jaagt op zichtbare indringers, schermt verdedigde capsules af en snijdt indringers in een doodlopende gang af door direct naar `gate[inv_pos]` te lopen als hij daar op tijd kan zijn.
  - Is de verdediger zelf bang (`scaredTimer > 0`), dan houdt hij een buffer van 2 tot 3 stappen aan (`desired = 2` of `3`, met `-60000` bij afstand `<= 1`) om niet opgegeten te worden.

---

## 4. Resultaten

Alle tests zijn gedraaid op de opgeschoonde eindversie van `myTeam.py` met Python 3.14.3 en `benchmark.py --swap -c`. Elk team speelt per kaart even vaak rood als blauw. Crashes en timeouts worden meegeteld.

### 4.1 `ApexPredators` (`myTeam.py`) op de vijf hoofdkaarten tegen `baselineTeam`

| Kaart | Potjes | W - L - G | Winst | Gem. score | Min / Max | Max. starttijd | Gem. tijd / zet | Max. tijd / zet |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `defaultCapture` | 20 | 20 - 0 - 0 | 100,0% | +17,20 | +12 / +18 | 78,6 ms | 0,41 ms | 1,21 ms |
| `alleyCapture` | 20 | 20 - 0 - 0 | 100,0% | +10,60 | +9 / +12 | 65,5 ms | 0,36 ms | 0,90 ms |
| `officeCapture` | 20 | 20 - 0 - 0 | 100,0% | +68,00 | +49 / +83 | 255,2 ms | 0,79 ms | 2,91 ms |
| `distantCapture` | 20 | 20 - 0 - 0 | 100,0% | +18,55 | +14 / +19 | 128,5 ms | 0,50 ms | 1,32 ms |
| `bloxCapture` | 20 | 20 - 0 - 0 | 100,0% | +35,45 | +33 / +40 | 45,8 ms | 0,34 ms | 1,20 ms |

W staat voor winst, L voor verlies en G voor gelijkspel.

### 4.2 Vergelijking van de drie iteraties en onderlinge wedstrijden

`FIXED_20` bevat alle 20 vaste kaarten met voedselstippen (de lege testkaart `testCapture` bevat 0 stippen en is apart toegelicht in sectie 4.4). `RANDOM` test op willekeurig gegenereerde kaarten.

| Iteratie / Wedstrijd | Kaarten | Potjes | W - L - G | Winst | Gem. score | Gem. zetten | Crashes / Timeouts |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Iteratie 1: `heuristicTeam` tegen `baselineTeam` | `FIXED_20` | 40 | 28 - 4 - 8 | 70,0% | +15,80 | 1115,7 | 0 / 0 |
| Iteratie 2: `VanguardTeamV2` tegen `baselineTeam` | `FIXED_20` | 200 | 194 - 1 - 5 | 97,0% | +17,71 | 1096,2 | 0 / 0 |
| **Iteratie 3: `ApexPredators` (`myTeam`) tegen `baselineTeam`** | **`FIXED_20`** | **200** | **196 - 4 - 0** | **98,0%** | **+31,75** | **994,0** | **0 / 0** |
| **Iteratie 3: `ApexPredators` (`myTeam`) tegen `baselineTeam`** | **`RANDOM`** | **200** | **199 - 1 - 0** | **99,5%** | **+24,39** | **1054,9** | **0 / 0** |
| **Iteratie 3: `ApexPredators` (`myTeam`) tegen `heuristicTeam`** | **`FIXED_20`** | **40** | **26 - 5 - 9** | **65,0%** | **+6,60** | **1182,0** | **0 / 0** |
| **Iteratie 3: `ApexPredators` (`myTeam`) tegen `heuristicTeam`** | **`RANDOM`** | **40** | **33 - 1 - 6** | **82,5%** | **+10,18** | **1184,5** | **0 / 0** |
| **Iteratie 3: `ApexPredators` (`myTeam`) tegen `VanguardTeamV2`** | **`FIXED_20`** | **40** | **30 - 5 - 5** | **75,0%** | **+13,22** | **1099,7** | **0 / 0** |
| **Iteratie 3: `ApexPredators` (`myTeam`) tegen `VanguardTeamV2`** | **`RANDOM`** | **40** | **32 - 5 - 3** | **80,0%** | **+9,53** | **1169,8** | **0 / 0** |

### 4.3 Wat we zien

![Benchmarkresultaten ApexPredators](screenshots/benchmark_results_chart.png)
*Figuur 1: Gemiddeld scoreverschil op de vijf hoofdkaarten (links) en de winst/gelijk/verlies-verdeling over `FIXED_20` en `RANDOM` (rechts).*

De opstart duurt hooguit `255,2 ms` (`officeCapture`), ver onder de limiet van 15 seconden. Een zet duurt gemiddeld `0,34` tot `0,79 ms`, met een piek van `2,91 ms` over alle 100 hoofdkaart-potjes (ruim onder de limiet van `1000 ms`, ook rekening houdend met de lagere kloksnelheid van een Raspberry Pi). Over alle gedraaide potjes traden **0 crashes en 0 timeouts** op.

Op alle vijf hoofdkaarten wint `ApexPredators` **100,0%** van de potjes tegen `baselineTeam`. Over 400 potjes (`FIXED_20` + `RANDOM`) wint het team 395 keer (`98,75%`) zonder enkel gelijkspel. Na het verhelpen van de flankerings- en multi-spook-bug in `two_ply_safety` steeg de winst in directe confrontaties tegen Iteratie 2 (`VanguardTeamV2`) bovendien van `70,0%` naar **75,0%** op `FIXED_20` en van `77,5%` naar **80,0%** op `RANDOM`.

### 4.4 Foutanalyse: waarom 98,0% / 99,5% in plaats van 100,0% over 400 potjes?

Wanneer we alle 21 layoutbestanden afzonderlijk testen, blijken twee specifieke oorzaken verantwoordelijk voor alle afwijkingen van 100%:

1. **De lege kaart `testCapture.lay` (alle gelijke spelen in `-l ALL`):** `testCapture` bevat enkel muren, startposities en één capsule, maar **0 voedselstippen**. Elk potje op deze kaart eindigt daardoor wiskundig onvermijdelijk in `0 - 0` (vandaar `189 - 3 - 8` bij `-l ALL`, tegenover `0` gelijke spelen op `FIXED_20`).
2. **Kluiskaarten `theVaultCapture` en `theVaultEscapeCapture` (de 4 verliezen op `FIXED_20`):** Op **18 van de 20** echte kaarten behaalt `ApexPredators` **100,0% winst** (waaronder `bowlingCapture`, `isolatedFortCapture`, `jumboCapture` en alle 5 hoofdkaarten). De enige nederlagen vallen op de twee Vault-kaarten, waar alle ~30 stippen én de krachtcapsule samen in één compacte kamer (`3 x 10` vakjes) liggen. Als de deels willekeurige aanvaller van `baselineTeam` bij toeval precies naar die capsule loopt (`scaredTimer = 40`) terwijl onze eigen aanvaller net door een spook in de smalle kluishals wordt onderschept, kan `baselineTeam` gedurende die 40 bange beurten in één rit `27+` stippen oprapen en via de eenrichtings-ontsnappingsgang direct winnen. Hetzelfde zeldzame capsule-effect verklaart het ene verlies (`1/200`) op `RANDOM`.

---

## 5. Analyse van het gedrag

De prestaties komen direct voort uit het samenspel van de modules in `myTeam.py`:

1. **Dubbele druk via `SUPPORT_ATTACK`:** Zodra de eigen helft veilig is, blijft de verdediger niet passief wachten maar schakelt hij over naar `SUPPORT_ATTACK`. In figuur 2 op `defaultCapture` (`TIME: 940`) zijn daardoor beide rode agents van `ApexPredators` als Pacman actief op de blauwe helft; het traject laat zien hoe de ene agent terugkeert en de andere om de blauwe verdediger heen flankeert.
2. **Afsnijden en direct scoren op open kaarten:** Op `bloxCapture` (figuur 3, `TIME: 900`, `SCORE: 18`) laat het rode traject zien hoe de verdediger een blauwe indringer op eigen helft onderschept, terwijl het oranje traject onderin de blauwe helft om het blok heen stippen verzamelt en terugkeert.
3. **Veilig navigeren in diepe kamers:** Op `officeCapture` (figuur 4, `TIME: 920`, `SCORE: 14`) voorkomen `_prune()`, `is_safe_tunnel_food()`, `can_escape()` en `two_ply_safety()` dat Pacman zich laat insluiten in de diepe kantoorruimtes. Het oranje traject laat zien hoe Pacman op tijd de bovenste ruimte verlaat en omkeert zodra de blauwe verdediger via de gang nadert, terwijl de rode verdediger onderin de grens bewaakt. Dit verklaart het gemiddelde scoreverschil van `+68,00` op `officeCapture`.
4. **Veilig schaduwen bij capsule-gevaar:** Wanneer een tegenstander op reguliere kaarten een capsule eet (`scaredTimer > 0`), valt de verdediger niet blind aan maar houdt hij `2` tot `3` stappen afstand. Zo blijft de verdediger in leven om direct na afloop van de timer toe te slaan.

---

## 6. Testruns

We hebben drie ontwikkelstappen getest en behouden in `eindopdracht/`:

1. `heuristicTeam.py`: iteratie 1 met lineaire gewichten (ook gebruikt als sparringpartner).
2. `VanguardTeamV2.py`: iteratie 2 met rolgescheiden A* en doodlopende gangen (referentie-opponent).
3. `ApexPredators.py` en `myTeam.py`: iteratie 3 (opgeschoond eindproduct) met `MazeAnalyzer`, `BeliefTracker`, `TeamBlackboard`, `can_escape`, `two_ply_safety` (voor alle nabije spoken) en gecorrigeerde flankering.

### 6.1 Echte GUI-screenshots met 15-staps traject-overlay

De onderstaande beelden zijn vastgelegd uit de echte wedstrijd-GUI (`captureGraphicsDisplay`), aangevuld met een traject-overlay van de laatste 15 stappen (rood/oranje voor `ApexPredators`, lichtblauw voor `baselineTeam`).

![Testrun 1 op defaultCapture](screenshots/run1_apexpredators_defaultCapture.png)
*Figuur 2: `ApexPredators` (rood/oranje pad) tegen `baselineTeam` (lichtblauw pad) op `defaultCapture` bij `TIME: 940` en `SCORE: 0`. Het rode traject laat zien dat de ene agent terugkeert over de grens terwijl het oranje traject via de bovenroute langs de blauwe verdediger flankeert (`SUPPORT_ATTACK`).*

![Testrun 2 op bloxCapture](screenshots/run2_apexpredators_bloxCapture.png)
*Figuur 3: `ApexPredators` (rood/oranje pad) tegen `baselineTeam` (lichtblauw pad) op `bloxCapture` bij `TIME: 900` en `SCORE: 18`. Het rode pad onderschept de blauwe indringer bovenin op eigen helft, terwijl het oranje pad onderin om het blok heen stippen verzamelt en terugkeert.*

![Testrun 3 op officeCapture](screenshots/run3_apexpredators_officeCapture.png)
*Figuur 4: `ApexPredators` (rood/oranje pad) tegen `baselineTeam` (lichtblauw pad) op `officeCapture` bij `TIME: 920` en `SCORE: 14`. Het oranje pad verlaat de bovenste kantoorruimte en keert op tijd om zodra de blauwe geest via de gang nadert (`can_escape` en `two_ply_safety`), terwijl het rode pad onderin de grens bewaakt.*

---

## 7. Bronnen

- DeNero, J., & Klein, D., 2014. *The Pac-Man Projects: Multi-Agent Capture the Flag*. University of California, Berkeley. https://inst.eecs.berkeley.edu/~cs188/
- Hart, P. E., Nilsson, N. J., & Raphael, B., 1968. A formal basis for the heuristic determination of minimum cost paths. *IEEE Transactions on Systems Science and Cybernetics*, 4, 100–107. https://doi.org/10.1109/TSSC.1968.300136
- Hogeschool van Amsterdam & Universiteit van Amsterdam, 2026. *Decision Making: Contest handleiding en Pacman Capture The Flag template*. Minor Autonome Systemen.
- Russell, S., & Norvig, P., 2020. *Artificial Intelligence: A Modern Approach* (4e ed.). Pearson.
