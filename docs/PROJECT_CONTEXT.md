# Projectcontext: Pacman Capture The Flag — Team ApexPredators

Dit document geeft de volledige context van het project voor **teamgenoten (Matin & Gabriel)** én voor **AI-assistenten in nieuwe chats**, zodat iedereen direct snapt hoe de codebase werkt, wat de eisen zijn en hoe we snel kunnen testen.

---

## 1. Overzicht & Doel

- **Vak:** Decision Making (Minor Autonome Systemen — HvA / UvA)
- **Doel:** Een sterk én goed uitlegbaar autonoom Pacman Capture The Flag team bouwen in `eindopdracht/ApexTeam_v2.py` + bijbehorend technisch verslag (`docs/Verslag_Pacman_Contest_DM_E.md`).
- **Gekozen inleverteam:** **`ApexTeam_v2.py`** (`eindopdracht/ApexTeam_v2.py`, gesynchroniseerd met `eindopdracht/myTeam.py`) — hybride multi-agent compositie met `MazeAnalyzer`, `BeliefTracker`, `TeamBlackboard`, `beam_food_target`, `can_escape`, `two_ply_safety` en dynamische rolwisseling (`ATTACK`, `DEFEND`, `SUPPORT_ATTACK`).
- **Mappenstructuur:**
  - `eindopdracht/` — actieve werkmap voor het eindproject (`myTeam.py` is het inleverbestand).
  - `tussenopdrachten/` — eerdere deelopdrachten (`search-3.12/`, `multiagent-3.12/`, `reinforcement-3.12/`).
  - `docs/` — projectcontext, rubric/eisen, technisch verslag (`.md` + `.pdf`) en screenshots.
  - **Alle nieuwe code en tests horen in `eindopdracht/`.**

---

## 2. Belangrijke Bestanden (`eindopdracht/`)

| Bestand | Rol | Aanpassen? |
| :--- | :--- | :--- |
| `ApexTeam_v2.py` | **Hoofdbestand (inleverbestand)** — Team ApexPredators V2 | **Ja** |
| `myTeam.py` | Identieke kopie van `ApexTeam_v2.py` voor standaard CLI-commando's | Synchroon met `ApexTeam_v2.py` |
| `baselineTeam.py` | Standaard contest-baseline (verplicht 100% winrate op hoofdkaarten) | Nee |
| `agents/ApexPredators.py` | Eerdere versie (V1, zonder Beam Search) | Nee (referentie) |
| `agents/heuristicTeam.py` | Sparringpartner: feature-based reflex/evaluatieteam | Nee (referentie) |
| `agents/VanguardTeam.py` / `agents/VanguardTeamV2.py` | Eerdere iteraties (Team Vanguard V1 / V2 met A* en dead-end detectie) | Nee (referentie) |
| `agents/myTeam_minimax_v7.py` | Experimentele Minimax-iteratie | Nee (referentie) |
| `benchmark.py` | **Snelle parallelle headless testrunner** (`delay_step=0`, multiprocessing) | Indien nodig |
| `gui_launcher.py` / `../Start_GUI.bat` | Visuele Tkinter-launcher om losse potjes live te bekijken | Nee |
| `capture.py`, `game.py`, `captureAgents.py`, `distanceCalculator.py`, `layout.py` | Contest-engine en hulpfuncties | **Niet aanpassen** |

> **Belangrijk:** Houd `capture.py` en `game.py` ongewijzigd, zodat lokaal testen exact overeenkomt met het officiële docent-toernooi.

---

## 3. Spelregels & Harde Constraints (Toernooi)

Zie ook `OPDRACHT_RUBRIC_EN_EISEN.md` en `pacman-competition-3-master/README.md`:

- **Teams:** 2v2 op een grid verdeeld in Rood (links, even indices `0, 2`) en Blauw (rechts, oneven indices `1, 3`).
- **Rollenswitch:** Op eigen helft ben je een **ghost** (verdediger), op vijandige helft een **Pacman** (aanvaller).
- **Punten:** Gepakte stippen (`numCarrying`) tellen pas als punten zodra je terugkeert naar je eigen helft. Word je gepakt door een vijandige ghost, dan respawnt je Pacman thuis en vallen je gedragen stippen terug op het bord.
- **Power Capsules:** Maakt tegenstanders `40` zetten lang bang (`scaredTimer = 40`).
- **Fog of War:** Je ziet tegenstanders alleen exact binnen Manhattan-afstand `<= 5` (`SIGHT = 5`) van jezelf of je teamgenoot. Daarbuiten krijg je alleen een ruisachtige afstandsmeting (`[-6, +6]`).
- **Limiet:** Maximaal `1200` totale zetten (`300` beurten per agent) of tot een team alle stippen op 2 na (`MIN_FOOD = 2` van `TOTAL_FOOD = 60`) heeft teruggebracht.
- **Hardware & Tijdslimieten (Raspberry Pi 5, 8 GB RAM):**
  - `registerInitialState`: max **15 seconden** opstarttijd.
  - `chooseAction`: max **1.0 seconde** per zet (3 waarschuwingen = diskwalificatie; > 3.0s op 1 zet = direct verlies).
  - **Geen background multithreading** in `myTeam.py` zelf, en geen crashes/unhandled exceptions.
  - **Verplicht:** 100% winrate tegen `baselineTeam`.

---

## 4. Architectuur van `myTeam.py` (Team ApexPredators)

`myTeam.py` bestaat uit vier hoofdcomponenten:

1. **`MazeAnalyzer` (eenmalig in `registerInitialState` + graafzoekmethoden)**
   - Bouwt de vrije-cellen graaf (`cells`, `nbrs`).
   - **Cul-de-sac pruning (`_prune`):** Pelt knopen met graad `<= 1` iteratief af en slaat voor elke doodlopende cel de toegangspoort (`gate`) en diepte (`depth`) op.
   - **`bfs(starts, blocked, max_dist)`:** Multi-source BFS voor exacte afstandsvelden om gevaarlijke vakjes heen.

2. **`BeliefTracker` (Bayesiaanse toestandsschatting)**
   - Houdt per tegenstander een discrete kansverdeling `p` (`B(s)`) bij buiten zichtbereik (`> 5` stappen).
   - `elapse()` verspreidt de kansmassa over buren met een kleine kans op stilstaan.
   - `observe()` filtert op geldige helft (`valid_cells`), negatieve zichtlijnen (`> SIGHT`) en sonarmetingen (`getDistanceProb`), en normaliseert de kansverdeling.

3. **`TeamBlackboard` (gedeeld geheugen & dynamische rollen)**
   - Berekent `border_crossings`, `dist_to_home`, `patrol_spots` en `max_border_dist` (Minimax-grensdekking).
   - Detecteert eliminaties/respawns en exacte voedselverdwijningen om beliefs scherp te stellen.
   - Wisselt dynamisch van rol (`_update_role_swap`) en activeert `SUPPORT_ATTACK` via `get_role()` zodra de eigen helft veilig is.

4. **`ApexBaseAgent` (`OffensiveAgent` & `DefensiveAgent`)**
   - **`attack()`:** Gebruikt `beam_food_target()` (Beam Search met breedte 5, diepte 4 over voedseldoelen inclusief terugweg naar de grens), `can_escape()` (ontsnappings-BFS), `two_ply_safety()` (lokale 2-ply Minimax tegen alle nabije spoken `<= 4` stappen), `is_safe_tunnel_food()`, flankering (`flank_target`) en `score_action()`.
   - **`defend()`:** Onderschept zichtbare indringers (inclusief `gate`- en uitgangsafsnijding), schaduwt op 2–3 stappen bij `scaredTimer > 0`, volgt onzichtbare indringers via `est_opp_pos()` of `alarm_pos`, en patrouilleert op centrale `patrol_spots`.

---

## 5. Snel Testen & Benchmarken

**Snelle parallelle benchmark (vol gas, 16 cores):**
```powershell
python benchmark.py -r myTeam -b baselineTeam -n 100 --swap -l RANDOM
```

**Testen tegen alle vaste layouts:**
```powershell
python benchmark.py -r myTeam -b heuristicTeam -n 40 --swap -l ALL
```

**Testen tegen eerdere iteratie (`VanguardTeamV2`):**
```powershell
python benchmark.py -r myTeam -b VanguardTeamV2 -n 40 --swap -l ALL
```

**Eén potje visueel bekijken (of gebruik `Start_GUI.bat`):**
```powershell
python capture.py -r myTeam -b baselineTeam -l defaultCapture --delay-step 0.02
```

---

## 6. Richtlijnen voor AI-assistenten in nieuwe chats

1. **Werkmap:** Pas alleen `eindopdracht/myTeam.py` aan (en houd `ApexPredators.py` synchroon). Laat `capture.py`, `game.py` en `distanceCalculator.py` met rust.
2. **Testen:** Gebruik altijd `benchmark.py` met `--swap` en meerdere layouts/seeds (`-l RANDOM` of `-l ALL`), niet slechts 1 potje op `defaultCapture`.
3. **Pi-budget:** Houd berekeningen per zet ruim onder `1.0s` (liefst `< 50 ms` op een moderne PC) zodat het team ook op een Raspberry Pi 5 nooit waarschuwingen of timeouts krijgt.
4. **Geen LaTeX in antwoorden/docs:** Gebruik gewone tekst en Markdown (geen `$...$` of `$$...$$`).
