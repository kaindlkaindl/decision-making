# Technisch Verslag: Pacman Capture The Flag — Team Vanguard (DM-E)

**Vak:** Decision Making (Minor Autonome Systemen, HvA / UvA)  
**Opdracht:** DM-E: Rapport (eerste kans)  
**Teamnaam:** Team Vanguard (`VanguardTeam.py` / `myTeam.py`)  
**Auteur:** Matin  
**Mede-auteur van de code:** Gabriel  
**Datum:** 30 november 2026  
**Python-versie:** >= 3.14 (getest op Python 3.14.3)

---

## 1. Probleemdefinitie

In *Pacman Capture The Flag* (CTF) spelen twee teams van elk twee autonome agents tegen elkaar op een tweedimensionaal doolhofrooster, verdeeld in een rode helft (links) en een blauwe helft (rechts). Elke agent vervult een contextafhankelijke rol: op de eigen helft fungeert de agent als verdedigende geest, terwijl hij na het oversteken van de middenlijn transformeert in een aanvallende Pacman. Een potje duurt maximaal 1200 zetten (300 per agent) of eindigt zodra een team op 2 stippen na al het vijandelijke voedsel heeft veiliggesteld.

Technisch gezien is dit een **multi-agent, adversarieel, gedeeltelijk waarneembaar beslissingsprobleem** met de volgende kernuitdagingen:

1. **Gedeeltelijke waarneembaarheid (Fog of War):** Tegenstanders zijn alleen exact zichtbaar binnen een Manhattan-afstand van <= 5 stappen. Daarbuiten ontvangt een agent slechts een ruisachtige afstandsmeting met uniforme foutmarge in [-6, +6].
2. **Uitgestelde beloning en risico-afweging:** Opgegeten stippen (`numCarrying`) leveren pas punten op nadat Pacman veilig terugkeert over de middenlijn. Wordt hij gepakt door een vijandelijke geest, dan respawnt hij op de startpositie en vallen alle gedragen stippen terug op het bord.
3. **Asymmetrische dreiging (Krachtcapsules):** Het eten van een krachtcapsule maakt vijandelijke geesten 40 beurten lang kwetsbaar (`scaredTimer > 0`). Een bange verdediger die Pacman aanraakt wordt zelf opgegeten en respawnt, waardoor de eigen helft tijdelijk onbeschermd blijft.
4. **Harde realtime- en hardwarelimieten:** De toernooi-engine draait op een Raspberry Pi (8 GB RAM) met een strikte limiet van maximaal 1,0 seconde rekentijd per zet (direct verlies bij > 3,0 seconde) en 15 seconden opstarttijd, zonder achtergrond-multithreading.

---

## 2. Toelichting methodeselectie

Binnen het vak *Decision Making* zijn verschillende technieken behandeld: *Uninformed/Informed Search* (BFS, Dijkstra, A*), *Multi-Agent Adversarial Search* (Minimax, Alpha-Beta, Expectimax), *Markov Decision Processes / Reinforcement Learning* (Value Iteration, Q-Learning) en regelgebaseerde *Finite State Machines* (FSM).

### Afweging van alternatieven

| Methodiek | Voordelen voor Pacman CTF | Nadelen voor Pacman CTF | Keuze |
| :--- | :--- | :--- | :--- |
| **Minimax / Expectimax** | Modelleert directe interactie met tegenstander nauwkeurig. | Hoge vertakkingsfactor (4 agents); buiten 5 stappen is positie onbekend (fog of war), waardoor diepe zoekbomen onbetrouwbaar en te traag zijn op een Raspberry Pi. | Niet gekozen |
| **Q-Learning / MDP** | Kan complex beleid leren zonder handmatige regels. | Grote toestandsruimte (bordindeling verschilt per layout, inclusief `RANDOM`-kaarten); leert slecht generaliseren over nieuwe doolhoven binnen de beschikbare rekentijd. | Niet gekozen |
| **Lineaire Heuristiek (Iteratie 1: `heuristicTeam`)** | Snel en eenvoudig te implementeren via feature-gewichten. | Gevoelig voor lokale optima en oscillatie bij gelijkwaardige zetten; moeilijk te balanceren tussen aanval en verdediging. | Alleen als sparringpartner |
| **Deterministische FSM + Voorberekende Doolhofafstand (`VanguardTeam`)** | Zeer snelle uitvoering (~1 ms/zet), volledige controle over risicobeheer, voorspelbaar gedrag en 100% verklaarbaar tijdens replay-assessments. | Minder adaptief tegen geavanceerde tegenstanders in diepe doodlopende gangen dan volledige Bayesiaanse filtering. | **Gekozen** |

### Onderbouwing van de gemaakte keuze

Wij hebben gekozen voor een **rolgescheiden Finite State Machine (FSM)** gecombineerd met **voorberekende kortste-pad-afstanden (`getMazeDistance`)** en een **voedsel-delta inbreker-alarm**. Daarnaast hebben wij ter vergelijking een geavanceerdere experimentele variant (`ApexPredators`) ontwikkeld met Bayesiaanse filtering en topologische dead-end pruning. Voor ons eindproduct (`myTeam.py` / `VanguardTeam`) kozen wij bewust voor de FSM-architectuur, omdat deze:
1. Ruim binnen het rekenbudget blijft (~1 ms per zet op PC);
2. Geen onverklaarbare randgevallen vertoont tijdens het mondelinge assessment;
3. Met eenvoudige, transparante regels consistent wint van de standaard `baselineTeam`.

---

## 3. Toelichting implementatie

De volledige implementatie staat in `pacman-competition-3-master/myTeam.py` (identiek aan `VanguardTeam.py`) en is opgebouwd rond drie klassen: `VanguardBaseAgent`, `VanguardOffenseAgent` en `VanguardDefenseAgent`.

### 3.1 Gedeelde basis en navigatie (`VanguardBaseAgent`)
In `registerInitialState` bepaalt elke agent eenmalig de x-coördinaten van de grens (`home_x` en `enemy_x`) op basis van `self.red` en verzamelt alle open grensovergangen (`border_crossings`) waar aan beide zijden geen muur staat.

De navigatiefunctie `get_best_action_towards(gameState, target_pos, avoid_positions)` gebruikt 1-stap lookahead: voor elke legale bewegingsactie (exclusief `Directions.STOP`) wordt de opvolgerstaat gegenereerd en de voorberekende doolhofafstand (`getMazeDistance`) tot `target_pos` bepaald. Posities in `avoid_positions` worden overgeslagen, tenzij alle zetten geblokkeerd zijn (nood-fallback om crashes of vastlopen te voorkomen).

### 3.2 Aanvalsagent (`VanguardOffenseAgent`)
De aanvaller werkt met drie strikt geprioriteerde toestanden:

1. **RETREAT (Terugkeren naar eigen helft):** Wordt actief zodra `my_state.isPacman` waar is en aan minstens één van de volgende voorwaarden is voldaan:
   - `numCarrying >= 3` (vroeg en veilig verzilveren in plaats van hebberig doorlopen);
   - `numCarrying >= 1` en een gevaarlijk spook binnen afstand `<= 4`;
   - `len(food_list) <= 2` (direct winnen);
   - `time_left < dist_to_border * 2 + 10` bij `numCarrying > 0` (tijdig verzilveren voor de 1200-zettenlimiet).
   De agent navigeert naar de dichtstbijzijnde grensovergang in `self.border_crossings`.
2. **CAPSULE (Krachtcapsule pakken):** Als er een spook nadert (`ghost_dist < 6`) en er een capsule dichterbij ligt dan dat spook, kiest de agent de capsule als doel.
3. **COLLECT (Stippen eten):** In alle andere gevallen loopt de agent naar de dichtstbijzijnde stip in `food_list`.

Om direct gevaar te mijden vult de aanvaller `forbidden_cells` met de positie van elk zichtbaar, niet-bang spook (`scaredTimer <= 2`) plus de 4 orthogonaal aangrenzende vakjes.

### 3.3 Verdedigingsagent (`VanguardDefenseAgent`)
De verdediger bewaakt uitsluitend de eigen helft via drie toestanden:

1. **INTERCEPT (Indringer onderscheppen):** Zodra een vijandelijke Pacman zichtbaar is (`opp.isPacman` binnen 5 stappen), wordt `alarm_pos` gewist en jaagt de verdediger op de dichtstbijzijnde indringer. Is de verdediger zelf bang (`scaredTimer > 0`), dan schakelt hij over naar een bufferstrategie: hij blijft op de eigen helft (`is_home(nxt)`) en maximaliseert `-abs(dist - 2.5)` voor `dist >= 2`. Zo hindert hij de tegenstander zonder zelf opgegeten te worden.
2. **ALARM (Inbreker-alarm in fog of war):** Elke beurt vergelijkt de agent `self.last_defending_food` met de actuele stippenvoorraad. Verdwijnt er een stip buiten zichtbereik, dan wordt `self.alarm_pos` gezet op de dichtstbijzijnde verdwenen stip en navigeert de verdediger daarheen tot afstand `<= 1`.
3. **PATROL (Grenspost):** Zonder zichtbare indringers of actief alarm positioneert de verdediger zich bij de middelste grensovergang (`border_crossings[len // 2]`).

---

## 4. Kwantitatieve analyse van resultaten

Alle tests zijn uitgevoerd met Python 3.14.3 via `benchmark.py` met `--swap` (elk team speelt zowel als Rood en als Blauw).

### 4.1 Resultaten `VanguardTeam` op de 5 hoofdborden vs. `baselineTeam`

| Layout | Potjes | W - L - T | Winrate | Gem. Score | Min / Max Score | Gem. CPU-tijd / potje |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `defaultCapture` | 2 | 2 - 0 - 0 | 100,0% | +9,50 | +7 / +12 | 0,71 s |
| `alleyCapture` | 2 | 2 - 0 - 0 | 100,0% | +2,00 | +1 / +3 | 0,72 s |
| `officeCapture` | 2 | 2 - 0 - 0 | 100,0% | +4,50 | +3 / +6 | 1,34 s |
| `distantCapture` | 2 | 2 - 0 - 0 | 100,0% | +11,50 | +11 / +12 | 0,96 s |
| `bloxCapture` | 2 | 2 - 0 - 0 | 100,0% | +20,50 | +8 / +33 | 0,59 s |

### 4.2 Bredere benchmarks en teamvergelijking

| Matchup | Layouts | Potjes | W - L - T | Winrate | Gem. Score | Gem. zetten | Fouten / Timeouts |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `VanguardTeam` vs `baselineTeam` | `RANDOM` | 16 | 16 - 0 - 0 | 100,0% | +14,38 | 1200,0 | 0 / 0 |
| `VanguardTeam` vs `baselineTeam` | `ALL` (alle vaste) | 16 | 13 - 0 - 3 | 81,2% | +10,75 | 1200,0 | 0 / 0 |
| `VanguardTeam` vs `heuristicTeam` | `ALL` (alle vaste) | 16 | 3 - 2 - 11 | 18,8% | +5,75 | 1200,0 | 0 / 0 |
| `ApexPredators` vs `baselineTeam` | `ALL` (alle vaste) | 16 | 16 - 0 - 0 | 100,0% | +23,06 | 826,4 | 0 / 0 |

### 4.3 Inzichten voor verbetering uit de kwantitatieve data
1. **Rekenprestaties:** `VanguardTeam` gebruikt 0,59 s tot 1,51 s CPU-tijd voor een volledig potje van 1200 zetten (~1 ms per zet). Dat geeft een veiligheidsmarge van bijna factor 1000 ten opzichte van de 1,0 s limiet.
2. **Standoffs en zetlimiet:** Alle potjes van `VanguardTeam` duren gemiddeld precies 1200,0 zetten (geen vroegtijdige knock-out zoals bij `ApexPredators` met 826,4 zetten). De drempel `numCarrying >= 3` levert constante winsten op, maar kost extra reistijd heen en weer naar de grens.
3. **Verbeterpotentieel op `ALL`:** De 3 gelijke spelen op `ALL` (en 11 gelijke spelen tegen `heuristicTeam`) tonen dat het team vast kan lopen in een patstelling wanneer een tegenstander een smalle grensovergang bewaakt.

---

## 5. Kwalitatieve analyse van resultaten

De kwantitatieve uitkomsten zijn direct te herleiden naar specifieke keuzes in de FSM-implementatie:

- **Waarom 100% winst op de 5 hoofdborden en `RANDOM` tegen `baselineTeam`:**  
  De standaard `baselineTeam`-aanvaller verzamelt te veel stippen voordat hij terugkeert en loopt vaak zonder ontwijking tegen onze verdediger aan. Doordat `VanguardOffenseAgent` al bij `numCarrying >= 3` (of `>= 1` bij gevaar) terugkeert en via `forbidden_cells` een buffer om spoken houdt, verliest ons team vrijwel geen verzamelde stippen. Tegelijkertijd vangt `VanguardDefenseAgent` via `alarm_pos` ook indringers die zich buiten de 5-stappen zichtlijn bevinden.
- **Waarom `scaredTimer > 0` geen grote achterstand oplevert:**  
  In tegenstelling tot naïeve verdedigers die bij een gegeten krachtcapsule op de aanvaller blijven inrennen en respawnen, houdt onze verdediger via `-abs(dist - 2.5)` precies 2 à 3 stappen afstand. Zodra de timer afloopt, kan hij direct weer aanvallen.
- **Waarom 3 gelijke spelen op `ALL` en moeite tegen `heuristicTeam`:**  
  `VanguardOffenseAgent` kiest altijd de dichtstbijzijnde stip en de dichtstbijzijnde grensovergang, zonder rekening te houden met doodlopende gangen (cul-de-sacs) of alternatieve flanken. Als een verdediger van de tegenstander bij de centrale doorgang kampeert, houdt `forbidden_cells` onze Pacman veilig tegen, maar ontbreekt er een mechanisme om om te lopen via een andere doorgang. Dit verklaart het verschil met `ApexPredators`, dat wél flankeert en tunnels snoeit.

---

## 6. Tussentijdse testruns en competitiedeelname

Voor de testserver (OneDrive-inleverbox) zijn meerdere variaties van ons project ingezet en lokaal gevalideerd:
1. **Variatie 1 (`heuristicTeam.py`):** Lineaire feature-evaluator (sparringpartner).
2. **Variatie 2 (`simpleTeam.py`):** Eerste FSM-versie met `RETREAT`/`COLLECT`/`PATROL`.
3. **Variatie 3 (`VanguardTeam.py` / `myTeam.py`):** Opgeschoonde PEP8-productieversie zonder ongebruikte imports en met volledige type-annotaties voor Python 3.14.
4. **Variatie 4 (`ApexPredators.py`):** Geavanceerde testversie met Bayesiaanse filtering en topologische tunnelanalyse voor vergelijking op de testserver.
5. **Variatie 5 (Swap-tests op `RANDOM` & vaste borden):** Validatie als zowel Rood als Blauw over 16+ potjes.

### 6.1 Screenshots van tussentijdse testruns

![Testrun 1: VanguardTeam vs baselineTeam op defaultCapture](screenshots/run1_vanguard_defaultCapture.png)
*Figuur 1: Tussentijdse testrun van `VanguardTeam` (rood) tegen `baselineTeam` (blauw) op `defaultCapture` (eindscore +12).*

![Testrun 2: VanguardTeam vs baselineTeam op bloxCapture](screenshots/run2_vanguard_bloxCapture.png)
*Figuur 2: Tussentijdse testrun van `VanguardTeam` tegen `baselineTeam` op `bloxCapture` (eindscore +13).*

![Testrun 3: VanguardTeam vs baselineTeam op officeCapture](screenshots/run3_vanguard_officeCapture.png)
*Figuur 3: Tussentijdse testrun van `VanguardTeam` tegen `baselineTeam` op `officeCapture` (eindscore +14).*

![Testrun 4: ApexPredators vs baselineTeam op defaultCapture](screenshots/run4_apexpredators_defaultCapture.png)
*Figuur 4: Vergelijkende testrun van experimentele variant `ApexPredators` tegen `baselineTeam` op `defaultCapture` (eindscore +10).*

---

## 7. Bronvermelding (APA)

- DeNero, J., & Klein, D. (2014). *The Pac-Man Projects: Multi-Agent Capture the Flag* [Software en opdrachtbeschrijving]. University of California, Berkeley. https://inst.eecs.berkeley.edu/~cs188/
- Hogeschool van Amsterdam & Universiteit van Amsterdam. (2026). *Decision Making: Contest handleiding en Pacman Capture The Flag template (`pacman-competition-3`)* [Cursusmateriaal]. Minor Autonome Systemen.
- Russell, S., & Norvig, P. (2020). *Artificial Intelligence: A Modern Approach* (4e ed.). Pearson.
- Van Rossum, G., Warsaw, B., & Coghlan, N. (2001). *PEP 8 – Style Guide for Python Code*. Python Software Foundation. https://peps.python.org/pep-0008/
