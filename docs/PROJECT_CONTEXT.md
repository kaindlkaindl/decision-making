# Projectcontext: Pacman Capture The Flag — Team Vanguard

Dit document geeft de volledige context van het project voor **teamgenoten (Matin & Gabriel)** én voor **AI-assistenten in nieuwe chats**, zodat iedereen direct snapt hoe de codebase werkt, wat de eisen zijn en hoe we snel kunnen testen.

---

## 1. Overzicht & Doel

- **Vak:** Decision Making (Minor Autonome Systemen — HvA / UvA)
- **Doel:** Een sterk én goed uitlegbaar autonoom Pacman Capture The Flag team bouwen in `eindopdracht/myTeam.py` + bijbehorend technisch verslag (`docs/Verslag_Pacman_Contest_DM_E.md`).
- **Gekozen inleverteam:** **Team Vanguard V2** (`eindopdracht/myTeam.py`) — bewuste balans tussen sterke prestaties (A*-padplanning + dead-end detectie + food-alarm + isolatie-overname) en volledige uitlegbaarheid tijdens het mondeling assessment.
- **Mappenstructuur:**
  - `eindopdracht/` — actieve werkmap voor het eindproject (`myTeam.py` is het inleverbestand).
  - `tussenopdrachten/` — eerdere deelopdrachten (`search-3.12/`, `multiagent-3.12/`, `reinforcement-3.12/`).
  - `docs/` — projectcontext, rubric/eisen, technisch verslag (`.md` + `.pdf`) en screenshots.
  - **Alle nieuwe code en tests horen in `eindopdracht/`.**

---

## 2. Belangrijke Bestanden (`eindopdracht/`)

| Bestand | Rol | Aanpassen? |
| :--- | :--- | :--- |
| `myTeam.py` | **Hoofdbestand (inleverbestand)** — Team Vanguard V2 | **Ja** |
| `baselineTeam.py` | Standaard contest-baseline (verplicht 100% winrate tegen halen) | Nee |
| `heuristicTeam.py` | Sparringpartner: feature-based reflex/evaluatieteam | Nee (referentie) |
| `VanguardTeam.py` | Eerdere iteratie (V1): FSM op 1-stap `getMazeDistance` | Nee (referentie) |
| `VanguardTeamV2.py` | Identieke kopie van `myTeam.py` (Team Vanguard V2) | Synchroon met `myTeam.py` |
| `benchmark.py` | **Snelle parallelle headless testrunner** (`delay_step=0`, multiprocessing) | Indien nodig |
| `gui_launcher.py` / `../Start_GUI.bat` | Visuele Tkinter-launcher om losse potjes live te bekijken | Nee |
| `capture.py`, `game.py`, `captureAgents.py`, `distanceCalculator.py`, `layout.py` | Contest-engine en hulpfuncties | **Niet aanpassen** |

> **Belangrijk:** Houd `capture.py` en `game.py` ongewijzigd, zodat lokaal testen exact overeenkomt met het officiële docent-toernooi.

---

## 3. Spelregels & Harde Constraints (Toernooi)

Zie ook `OPDRACHT_RUBRIC_EN_EISEN.md` en `pacman-competition-3-master/README.md`:

- **Teams:** 2v2 op een grid verdeeld in Rood (links, even indices `0, 2`) en Blauw (rechts, odd indices `1, 3`).
- **Rollenswitch:** Op eigen helft ben je een **ghost** (verdediger), op vijandige helft een **Pacman** (aanvaller).
- **Punten:** Gepakte stippen (`numCarrying`) tellen pas als punten zodra je terugkeert naar je eigen helft. Word je gepakt door een vijandige ghost, dan respawnt je Pacman thuis en vallen je gedragen stippen terug op het bord.
- **Power Capsules:** Maakt tegenstanders `40` zetten lang bang (`scaredTimer = 40`).
- **Fog of War:** Je ziet tegenstanders alleen exact binnen Manhattan-afstand `<= 5` (`SIGHT_RANGE = 5`) van jezelf of je teamgenoot. Daarbuiten krijg je alleen een ruisachtige afstandsmeting (`[-6, +6]`).
- **Limiet:** Maximaal `1200` totale zetten (`300` beurten per agent) of tot een team alle stippen op 2 na (`MIN_FOOD = 2` van `TOTAL_FOOD = 60`) heeft teruggebracht.
- **Hardware & Tijdslimieten (Raspberry Pi 5, 8 GB RAM):**
  - `registerInitialState`: max **15 seconden** opstarttijd.
  - `chooseAction`: max **1.0 seconde** per zet (3 waarschuwingen = diskwalificatie; > 3.0s op 1 zet = direct verlies).
  - **Geen background multithreading** in `myTeam.py` zelf, en geen crashes/unhandled exceptions.
  - **Verplicht:** 100% winrate tegen `baselineTeam`.

---

## 4. Architectuur van `myTeam.py` (Team Vanguard V2)

`myTeam.py` bestaat uit drie hoofdklassen:

1. **`VanguardBaseAgent` (eenmalig in `registerInitialState` + gedeelde navigatie)**
   - Bouwt de vrije-cellen graaf (`neighbors`) en bepaalt alle open grensovergangen (`border_crossings`).
   - **Dead-end pruning (`_find_dead_ends`):** Pelt knopen met graad `<= 1` iteratief af en slaat doodlopende gangen op in `self.dead_ends`.
   - **`is_reachable(pos1, pos2)`:** Controleert of `getMazeDistance(pos1, pos2) < 10000` om afgescheiden kaartgebieden (zoals `bowlingCapture`) veilig af te vangen.
   - **`astar_action(gameState, targets, danger_costs)`:** Plant via een priority queue (`heapq`) het goedkoopste pad met `f(n) = g(n) + h(n)`, waarbij elke stap `1.0 + danger_costs.get(nxt, 0.0)` kost en `h(n)` de kortste `getMazeDistance` naar een bereikbaar doel is.
   - **`choose_offense_action(gameState)`:** Bouwt strafkosten rond zichtbare spoken (`+1000`, `+200`, `+30`) en in `dead_ends` (`+80` zodra `ghost_dist <= 6`), pakt capsules als de agent afgesloten is van stippen, en kiest anders tussen `RETREAT`, `CAPSULE` en `COLLECT`.

2. **`VanguardOffenseAgent`**
   - Voert elke beurt `choose_offense_action(gameState)` uit om stippen te verzamelen en bij `numCarrying >= 3` (of gevaar op afstand `<= 4`) veilig terug te keren naar de veiligste grensovergang.

3. **`VanguardDefenseAgent`**
   - Controleert in `registerInitialState` eenmalig of de vaste aanvaller vanaf de start bij vijandelijke stippen kan komen (`self.offense_isolated`).
   - Kiest per beurt in volgorde uit: `INTERCEPT` (jaagt op zichtbare indringers, of schaduwt op ~2.5 stappen afstand als `scaredTimer > 0`), isolatie-overname (`choose_offense_action` op gescheiden kaarten zoals `bowlingCapture`), `ALARM` (onderzoekt verdwenen verdedigde stippen via `alarm_pos`), en `PATROL` (bewaakt de middelste bereikbare grensovergang).

---

## 5. Snel Testen & Benchmarken (Waarom standaard traag is vs. hoe wij testen)

- **Waarom `capture.py` standaard traag is:**
  - `capture.py` heeft standaard `--delay-step 0.03` (`time.sleep(0.03)` per zet in `game.py`), ook met `-q` of `-Q`. Dat kost ~38 seconden per potje!
  - Daarnaast draait `capture.py -n 100` alle potjes sequentieel op 1 CPU-core.
  - De engine is pure Python op de CPU (een GPU wordt niet gebruikt voor simulatie).
- **Werkelijke snelheid:** Met `delay_step=0` duurt 1 potje ~1.2 seconden op 1 core. Op een 16-thread CPU draait `benchmark.py` **100 potjes in ~8–12 seconden**.

### Handige commando's (uitvoeren in `eindopdracht/`)

**Snelle parallelle benchmark (vol gas, 16 cores):**
```powershell
python benchmark.py -r myTeam -b baselineTeam -n 100 --swap -l RANDOM
```

**Testen tegen alle vaste layouts:**
```powershell
python benchmark.py -r myTeam -b heuristicTeam -n 40 --swap -l ALL
```

**Veilig testen tijdens gamen / Discord (beperkte workers + lage Windows-prioriteit):**
```powershell
python benchmark.py -r myTeam -b baselineTeam -n 40 -w 4 --low-priority --swap
```

**Eén potje visueel bekijken (of gebruik `Start_GUI.bat`):**
```powershell
python capture.py -r myTeam -b baselineTeam -l defaultCapture --delay-step 0.02
```

**Losse CLI-run zonder GUI en zonder sleep:**
```powershell
python capture.py -r myTeam -b baselineTeam -Q -n 5 --delay-step 0
```

---

## 6. Richtlijnen voor AI-assistenten in nieuwe chats

1. **Werkmap:** Pas alleen `eindopdracht/myTeam.py` aan. Laat `capture.py`, `game.py` en `distanceCalculator.py` met rust.
2. **Testen:** Gebruik altijd `benchmark.py` met `--swap` en meerdere layouts/seeds (`-l RANDOM` of `-l ALL`), niet slechts 1 potje op `defaultCapture`.
3. **Pi-budget:** Houd berekeningen per zet ruim onder `1.0s` (liefst `< 50 ms` op een moderne PC) zodat het team ook op een Raspberry Pi 5 nooit waarschuwingen of timeouts krijgt.
4. **Geen LaTeX in antwoorden/docs:** Gebruik gewone tekst en Markdown (geen `$...$` of `$$...$$`).
