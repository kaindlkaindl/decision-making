# Projectcontext: Pacman Capture The Flag — Team Vanguard

Dit document geeft de volledige context van het project voor **teamgenoten (Matin & Gabriel)** én voor **AI-assistenten in nieuwe chats**, zodat iedereen direct snapt hoe de codebase werkt, wat de eisen zijn en hoe we snel kunnen testen.

---

## 1. Overzicht & Doel

- **Vak:** Decision Making (Minor Autonome Systemen — HvA / UvA)
- **Doel:** Een sterk én goed uitlegbaar autonoom Pacman Capture The Flag team bouwen in `eindopdracht/myTeam.py` + bijbehorend technisch verslag (`docs/Verslag_Pacman_Contest_DM_E.md`).
- **Gekozen inleverteam:** **Team Vanguard V2** (`eindopdracht/myTeam.py`) — bewuste balans tussen sterke prestaties (A*-padplanning + dead-end detectie + food-alarm) en volledige uitlegbaarheid tijdens het mondeling assessment (i.p.v. het complexere `ApexPredators.py`).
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
| `simpleTeam.py` | Sparringpartner: simpele Finite State Machine | Nee (referentie) |
| `ApexPredators.py` | Alternatief/complexer experiment (Bayes + topology) | Nee (referentie) |
| `experiments/` | Overige oude experimenten (`VanguardTeam.py`, `VanguardTeamV2.py`, `myTeam_minimax_v7.py`, `apexTeam.py`) | Nee |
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

## 4. Architectuur van `myTeam.py` (Team ApexPredators)

`myTeam.py` bestaat uit vier hoofdonderdelen:

1. **`MazeAnalyzer` (eenmalig in `registerInitialState`)**
   - Bouwt het vrije-cellen graph (`cells`, `nbrs`).
   - **Cul-de-sac / Dead-end pruning (`_prune`):** Pellt cellen met graad <= 1 weg en slaat per doodlopende gangcel de ingang (`gate`) en diepte (`depth`) op.
   - **`dijkstra(start, extra_cost)`:** Berekent kortste paden waarbij elk bezocht vakje `1.0 + extra_cost.get(n, 0.0)` kost.

2. **`BeliefTracker` (Bayesiaanse filter per tegenstander)**
   - Houdt een kansverdeling `self.p` bij over alle mogelijke posities van elke tegenstander.
   - **`elapse()`:** Verspreidt kansmassa naar aangrenzende cellen + blijven staan.
   - **`observe(...)`:** Zet exacte positie (`p = 1.0`) als de tegenstander zichtbaar is; filtert anders alle cellen binnen `SIGHT = 5` van teamgenoten weg en weegt met `gameState.getDistanceProb(...)`.
   - **Inbreker-alarm (`update_info`):** Als een eigen verdedigde stip verdwijnt (`eaten`), wordt de meest waarschijnlijke tegenstander direct op die cel vastgezet (`set_point`) en wordt `alarm_pos` gezet.

3. **`ApexBaseAgent` (gedeelde logica & coördinatie)**
   - Gedeeld blackboard via class-attributen `ApexBaseAgent.scare_end` (globale capsule-timer) en `ApexBaseAgent.targets` (voorkomt dat beide agents hetzelfde voedsel kiezen).
   - **`get_threats`:** Zichtbare gevaarlijke ghosts krijgen gewicht `1.0`; geschatte ghosts (`conf >= 0.3` op vijandelijk terrein, als `scared_left <= 6`) krijgen gewicht `0.6`.
   - **`build_cost`:** Zet strafkosten op vijandelijke vakjes rond spoken (`0/1: 1000.0`, `2: 60.0`, `3: 20.0`, `4: 6.0`) en `+600.0 * w` in doodlopende gangen wanneer het spook eerder bij de `gate` kan zijn dan wij eruit zijn (`dist(g, gate) <= dist(me, gate) + 2 * depth + 1`).
   - **`attack`:** Kiest tussen naar huis terugkeren (`carrying >= limit`, `dg <= 6`, `dg_est <= 4`, `len(food) <= 2`, of bijna geen zetten over), capsule pakken bij gevaar, of voedsel kiezen met `goal commitment` (`-3.0` bonus voor `current_target`).
   - **`defend`:** Jaagt op zichtbare indringers (`greedy_action` met `home_only=True`), blokkeert bij `scaredTimer > 0` op ~2.5 stappen afstand (`scared_block`), volgt hoge belief-massa (`best_mass >= 0.5`) of `alarm_pos` (`alarm_age < 25`), en patrouilleert anders bij de meest waarschijnlijke `border_crossings`.

4. **`OffensiveAgent` & `DefensiveAgent`**
   - `OffensiveAgent` draait altijd `attack()`.
   - `DefensiveAgent` draait normaal `defend()`, maar schakelt naar `attack(partner_mode=True)` als we achterstaan in de laatste 90 rondes (`score < 0 and moves_left <= 90 and not invader_visible`), en schakelt terug zodra we voor/gelijk staan en hij terug op eigen helft is.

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
