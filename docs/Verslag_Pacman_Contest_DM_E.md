# Technisch Verslag: Pacman Capture The Flag (DM-E)

**Vak:** Decision Making (Minor Autonome Systemen, HvA / UvA)  
**Opdracht:** DM-E: Rapport (eerste kans)  
**Team:** Team Vanguard V2 (`VanguardTeamV2.py` / `myTeam.py`)  
**Auteur:** Matin  
**Mede-auteur van de code:** Gabriel  
**Datum:** 30 november 2026  
**Python-versie:** >= 3.14 (getest op Python 3.14.3)

---

## 1. Probleemdefinitie

In *Pacman Capture The Flag* (CTF) spelen twee teams van twee agents tegen elkaar op een tweedimensionaal doolhofrooster (rood links, blauw rechts). Op de eigen helft fungeert een agent als verdedigende geest; zodra hij de middenlijn oversteekt, wordt hij een aanvallende Pacman. Een wedstrijd duurt maximaal 1200 zetten (300 per agent) of eindigt zodra een team op 2 stippen na al het vijandelijke voedsel heeft veiliggesteld.

Het probleem is een multi-agent, zero-sum, gedeeltelijk waarneembaar beslissingsprobleem met vier agents en vijf discrete acties (`North`, `South`, `East`, `West`, `Stop`) (DeNero & Klein, 2014). De belangrijkste moeilijkheden zijn:

1. **Gedeeltelijke waarneembaarheid (Fog of War):** Tegenstanders zijn alleen exact zichtbaar binnen een Manhattan-afstand van <= 5 stappen. Daarbuiten geeft de engine alleen een ruisachtige afstandsmeting met een foutmarge in [-6, +6].
2. **Uitgestelde beloning:** Verzamelde stippen (`numCarrying`) tellen pas als punten zodra Pacman terugkeert naar de eigen helft. Wordt hij gepakt, dan respawnt hij op de startpositie en vallen alle gedragen stippen terug op het bord.
3. **Doolhoftopologie en krachtcapsules:** Smalle doorgangen en doodlopende gangen (*dead-ends*) vergroten de kans om klemgezet te worden. Een krachtcapsule maakt vijandelijke geesten 40 beurten lang `scared`. Een bange geest die Pacman aanraakt respawnt zelf, waardoor de eigen helft tijdelijk open ligt.
4. **Hardwarelimieten:** De toernooi-server draait op een Raspberry Pi (8 GB RAM) met maximaal 1,0 seconde rekentijd per zet (> 3,0 seconde is direct verlies) en 15 seconden opstarttijd, zonder achtergrond-multithreading.

---

## 2. Toelichting methodeselectie

Voor dit probleem hebben wij vier aanpakken uit de lesstof naast elkaar gezet:

| Methodiek | Voordelen | Nadelen | Keuze |
| :--- | :--- | :--- | :--- |
| **Minimax / Expectimax** | Modelleert directe interactie tussen agents. | Grote vertakkingsfactor (4 agents); buiten 5 stappen is positie onbekend en diep zoeken is te traag voor de Pi. | Niet gekozen |
| **Q-Learning / MDP** | Leert gedrag zonder vaste regels. | Toestandsruimte is te groot en wisselt per layout (`RANDOM`), waardoor het beleid slecht generaliseert. | Niet gekozen |
| **Lineaire Heuristiek (`heuristicTeam`)** | Snel en eenvoudig via feature-gewichten. | Blijft snel hangen in lokale optima en gaat oscilleren bij gelijke scores. | Sparringpartner |
| **FSM + A* + Dead-End Detectie (`VanguardTeamV2`)** | Snel (~1 ms/zet), loopt om spoken heen via A*, vermijdt doodlopende gangen en blijft goed uitlegbaar. | Geen Bayesiaanse schatting voor tegenstanders buiten zichtbereik van 5 stappen. | **Gekozen** |

Wij hebben gekozen voor een rolgescheiden Finite State Machine (FSM) (Russell & Norvig, 2020) gecombineerd met A*-padplanning (`f(n) = g(n) + h(n)`), vooraf berekende dead-end detectie en een voedsel-alarm op basis van verdwenen stippen.

In onze eerste versie (`VanguardTeam.py`) gebruikten wij 1-stap lookahead op `getMazeDistance`. In V2 is dat vervangen door A* met strafkosten rond spoken, zodat Pacman automatisch een alternatieve grensovergang kiest als een geest de kortste route blokkeert. Ter vergelijking bouwden wij ook een uitgebreidere variant (`ApexPredators.py`) met een volledige Bayesiaanse `BeliefTracker`. Voor het eindproduct kozen wij bewust voor `VanguardTeamV2`, omdat het ruim binnen de 1,0 s tijdslimiet blijft, stabiel wint van de baseline en goed uit te leggen is tijdens het replay-assessment.

---

## 3. Toelichting implementatie

De uiteindelijke code staat in `pacman-competition-3-master/myTeam.py` (gelijk aan `VanguardTeamV2.py`) en bestaat uit drie klassen: `VanguardBaseAgent`, `VanguardOffenseAgent` en `VanguardDefenseAgent`.

### 3.1 Basis, dead-end detectie en A*-navigatie (`VanguardBaseAgent`)
In `registerInitialState` bepaalt elke agent eenmalig de grenslijnen (`home_x`, `enemy_x`), alle open grensovergangen (`border_crossings`) en de directe buren per vrije cel (`self.neighbors`). Daarna roept hij `_find_dead_ends()` aan: alle knopen met graad <= 1 worden iteratief afgepeld, zodat alle doodlopende gangen in `self.dead_ends` staan opgeslagen.

De methode `astar_action(gameState, targets, danger_costs)` zoekt met een priority queue (`heapq`) het goedkoopste pad naar het dichtstbijzijnde doel in `targets`:
- `g(n)` is de som van de stapkosten (`1.0 + danger_costs.get(nxt, 0.0)` per bezocht vakje);
- `h(n)` is `min(getMazeDistance(nxt, t) for t in targets)`, wat een toelaatbare heuristiek is omdat het de echte doolhofafstand zonder strafkosten geeft.
De functie geeft de eerste stap van dat pad terug. Als alle buurvakjes onbereikbaar lijken, valt hij terug op de buur met de kleinste `getMazeDistance`.

### 3.2 Aanvalsagent (`VanguardOffenseAgent`)
De aanvaller maakt eerst een strafkostenkaart (`danger_costs`) voor zichtbare, gevaarlijke spoken (`scaredTimer <= 2`, omdat een spook dat bijna niet meer bang is direct weer gevaar oplevert). Het vakje van het spook krijgt `+1000`, afstand 1 krijgt `+200` en afstand 2 krijgt `+30`. Zodra een spook binnen `<= 6` stappen is, krijgen alle vijandelijke vakjes in `self.dead_ends` `+80` extra strafkost. Daarna kiest de aanvaller uit drie toestanden:

1. **RETREAT:** Actief zodra Pacman `numCarrying >= 3` stippen draagt, `numCarrying >= 1` heeft bij een spook binnen afstand 4, er nog maximaal 2 stippen liggen, of de tijd bijna op is (`time_left < dist_to_border * 2 + 10` bij `numCarrying > 0`). A* krijgt alle `self.border_crossings` als doel, waardoor Pacman automatisch naar de veiligste open doorgang loopt.
2. **CAPSULE:** Als er een spook binnen 6 stappen is en een krachtcapsule dichterbij ligt dan dat spook, plant A* een pad naar de capsule.
3. **COLLECT:** In alle andere gevallen plant A* het goedkoopste pad naar de dichtstbijzijnde stip in `food_list`.

### 3.3 Verdedigingsagent (`VanguardDefenseAgent`)
De verdediger blijft op de eigen helft en heeft ook drie toestanden:

1. **INTERCEPT:** Als er een vijandelijke Pacman zichtbaar is, wordt `alarm_pos` gewist en achtervolgt de verdediger hem via A*. Is de verdediger zelf `scared` (`scaredTimer > 0`), dan blijft hij op de eigen helft (`is_home(nxt)`) en kiest hij de zet die `-abs(dist - 2.5)` maximaliseert voor `dist >= 2`. Zo hindert hij de aanvaller op 2 tot 3 stappen afstand zonder opgegeten te worden.
2. **ALARM:** Elke beurt vergelijkt de verdediger zijn huidige stippenvoorraad met `self.last_defending_food`. Verdwijnt er een stip buiten het zichtveld, dan wordt `self.alarm_pos` op die plek gezet en loopt hij daarheen tot afstand `<= 1`.
3. **PATROL:** Zonder indringers en zonder alarm bewaakt hij de middelste grensovergang (`border_crossings[len // 2]`).

---

## 4. Kwantitatieve analyse van resultaten

Alle benchmarks zijn gedraaid onder Python 3.14.3 met `benchmark.py --swap` (elk team speelt zowel Rood als Blauw).

### 4.1 Resultaten `VanguardTeamV2` op de 5 hoofdborden tegen `baselineTeam`

| Layout | Potjes | W - L - T | Winrate | Gem. Score | Min / Max Score | Gem. CPU-tijd / potje |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `defaultCapture` | 2 | 2 - 0 - 0 | 100,0% | +13,00 | +8 / +18 | 0,72 s |
| `alleyCapture` | 2 | 2 - 0 - 0 | 100,0% | +3,50 | +3 / +4 | 0,77 s |
| `officeCapture` | 2 | 2 - 0 - 0 | 100,0% | +31,00 | +30 / +32 | 1,36 s |
| `distantCapture` | 2 | 2 - 0 - 0 | 100,0% | +16,00 | +15 / +17 | 0,98 s |
| `bloxCapture` | 2 | 2 - 0 - 0 | 100,0% | +20,00 | +13 / +27 | 0,61 s |

### 4.2 Bredere benchmarks en vergelijking met andere teams

| Matchup | Layouts | Potjes | W - L - T | Winrate | Gem. Score | Gem. zetten | Fouten / Timeouts |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `VanguardTeamV2` vs `baselineTeam` | `RANDOM` | 16 | 16 - 0 - 0 | 100,0% | +13,38 | 1200,0 | 0 / 0 |
| `VanguardTeamV2` vs `baselineTeam` | `ALL` (alle vaste) | 16 | 14 - 0 - 2 | 87,5% | +14,62 | 1179,1 | 0 / 0 |
| `VanguardTeamV2` vs `heuristicTeam` | `ALL` (alle vaste) | 16 | 10 - 2 - 4 | 62,5% | +4,69 | 1188,8 | 0 / 0 |
| `ApexPredators` vs `baselineTeam` | `ALL` (alle vaste) | 16 | 16 - 0 - 0 | 100,0% | +23,06 | 826,4 | 0 / 0 |

### 4.3 Wat de cijfers laten zien
De CPU-tijd per volledig potje ligt tussen 0,61 s en 1,57 s (~1 ms per zet), ruim onder de limiet van 1,0 s per zet. De toevoeging van A* en dead-end detectie in V2 gaf vooral winst op smalle kaarten: op `officeCapture` steeg de gemiddelde score van +4,50 (in V1) naar +31,00, en tegen `heuristicTeam` ging de winrate van 18,8% omhoog naar 62,5%. De 2 resterende gelijke spelen op `ALL` laten zien dat het team nog punten laat liggen als tegenstanders zich buiten het zichtveld van 5 stappen ophouden.

---

## 5. Kwalitatieve analyse van resultaten

De behaalde scores sluiten direct aan op de keuzes in de code. Omdat `VanguardOffenseAgent` al bij 3 stippen terugkeert naar `border_crossings`, levert hij regelmatig kleine hoeveelheden punten in voordat een verdediger hem inhaalt (te zien in Figuur 2 op `bloxCapture`, eindscore +22). Tegelijkertijd vangt het voedsel-alarm (`alarm_pos`) indringers op die via een andere route binnensluipen.

Op kaarten met smalle gangen zoals `officeCapture` (Figuur 3, eindscore +24) liep V1 met 1-stap lookahead vaak vast tegenover een verdedigende geest. Door `_find_dead_ends()` en de `+80` strafkost mijdt Pacman doodlopende gangen zodra er gevaar in de buurt is, terwijl A* automatisch een andere grensovergang kiest. Wanneer de eigen verdediger `scared` is, voorkomt de 2,5-stappen buffer dat hij wordt opgegeten en 40 beurten lang uit het spel ligt.

Het verschil met `ApexPredators` (Figuur 4, 100% op `ALL` in gemiddeld 826,4 zetten) zit vooral in de afwezigheid van Bayesiaanse positie-inschatting: `VanguardTeamV2` reageert alleen op geesten binnen 5 stappen, wat op enkele vaste layouts uit `ALL` nog tot een gelijkspel leidt.

---

## 6. Tussentijdse testruns en competitiedeelname

Voor de OneDrive-testserver en lokale validatie zijn vijf variaties getest:
1. `heuristicTeam.py`: lineaire feature-evaluator als sparringpartner.
2. `simpleTeam.py`: eerste FSM-opzet (`RETREAT`, `COLLECT`, `PATROL`).
3. `VanguardTeam.py`: V1 van het FSM-team zonder A* en dead-end detectie.
4. `VanguardTeamV2.py` / `myTeam.py`: definitieve V2 met A* (`astar_action`) en dead-end detectie (`_find_dead_ends`).
5. `ApexPredators.py`: uitgebreide testvariant met Bayesiaanse filtering voor vergelijking op de testserver.

### 6.1 Screenshots van tussentijdse testruns

![Testrun 1: VanguardTeamV2 vs baselineTeam op defaultCapture](screenshots/run1_vanguard_defaultCapture.png)
*Figuur 1: Testrun van `VanguardTeamV2` (rood) tegen `baselineTeam` (blauw) op `defaultCapture` (eindscore +8).*

![Testrun 2: VanguardTeamV2 vs baselineTeam op bloxCapture](screenshots/run2_vanguard_bloxCapture.png)
*Figuur 2: Testrun van `VanguardTeamV2` (rood) tegen `baselineTeam` (blauw) op `bloxCapture` (eindscore +22).*

![Testrun 3: VanguardTeamV2 vs baselineTeam op officeCapture](screenshots/run3_vanguard_officeCapture.png)
*Figuur 3: Testrun van `VanguardTeamV2` (rood) tegen `baselineTeam` (blauw) op `officeCapture` (eindscore +24).*

![Testrun 4: ApexPredators vs baselineTeam op defaultCapture](screenshots/run4_apexpredators_defaultCapture.png)
*Figuur 4: Testrun van `ApexPredators` (rood) tegen `baselineTeam` (blauw) op `defaultCapture` (eindscore +10).*

---

## 7. Bronvermelding (APA)

- DeNero, J., & Klein, D. (2014). *The Pac-Man Projects: Multi-Agent Capture the Flag* [Software en opdrachtbeschrijving]. University of California, Berkeley. https://inst.eecs.berkeley.edu/~cs188/
- Hogeschool van Amsterdam & Universiteit van Amsterdam. (2026). *Decision Making: Contest handleiding en Pacman Capture The Flag template (`pacman-competition-3`)* [Cursusmateriaal]. Minor Autonome Systemen.
- Russell, S., & Norvig, P. (2020). *Artificial Intelligence: A Modern Approach* (4e ed.). Pearson.
- Van Rossum, G., Warsaw, B., & Coghlan, N. (2001). *PEP 8 – Style Guide for Python Code*. Python Software Foundation. https://peps.python.org/pep-0008/
