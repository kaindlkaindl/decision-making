# Mondeling Spiekbriefje — Team ApexPredators (`eindopdracht/ApexTeam_v2.py`)

Dit spiekbriefje klopt **1-op-1** met de code die jullie inleveren in `eindopdracht/ApexTeam_v2.py` (en `myTeam.py`). Alle antwoorden zijn geschreven zodat je ze binnen **30–60 seconden** aan de docent kunt uitleggen als hij een replay pauzeert.

---

## 1. De 4 bouwstenen in 20 seconden (als de docent vraagt: *"Hoe werkt jullie team?"*)
1. **`MazeAnalyzer` (bij opstart):** Bouwt één keer de graaf van vrije vakjes en knipt met `_prune()` alle doodlopende gangen weg. Van elk vakje in zo'n gang weten we de uitgang (`gate`) en de diepte (`depth`).
2. **`BeliefTracker` (in de mist):** Buiten 5 Manhattan-stappen zien we vijanden niet. Per vijand houden we een kansverdeling bij: elke zet schuift de kans mee naar de buren (`elapse`) en daarna filteren we op speelhelft (`isPacman`), zichtlijnen (`> 5` stappen) en de sonarmeting (`observe`, kans `1/13` binnen `[-6, +6]`).
3. **`TeamBlackboard` (samenwerking):** Gedeeld geheugen tussen onze twee agents. Ziet wanneer eigen stippen verdwijnen (voedsel-alarm), wanneer een vijand doodgaat (reset naar startplek) en wisselt dynamisch tussen `ATTACK`, `DEFEND` en `SUPPORT_ATTACK` (mee-aanvallen zodra onze helft veilig is).
4. **`ApexBaseAgent` (actiekeuze + Beam Search):** Gebruikt snelle multi-source `bfs()` voor afstanden, `beam_food_target()` om in rustige situaties een slim rondje langs 4 stippen (inclusief terugweg naar huis) te plannen, `can_escape()` + `two_ply_safety()` om niet klem te lopen, en kiest per beurt de legale actie met de hoogste score (`score_action` of `score_def_action`).

---

## 2. Veelgestelde "Waarom doet hij dit?"-vragen tijdens een replay

### Vraag A: *"Waarom draait jullie Pacman hier om terwijl er nog een stip vlak voor hem ligt?"*
- **Reden 1 — Genoeg buit (`must_return`):** Op normale kaarten gaat hij naar huis bij `6` of `9` stippen (`map_scale_limit`, of `12` op hele brede kaarten / als spoken bang zijn), óf eerder als hij al buit draagt en er een spook dichtbij komt (bijv. `>= 3` stippen en spook `<= 3` stappen, of weinig tijd over). Over de grens stappen met buit geeft `+22000 * carrying`.
- **Reden 2 — Doodlopende gang (`is_safe_tunnel_food`):** Ligt de stip in een doodlopende gang (`f in maze.gate`), dan pakken we hem alleen als onze heenweg + de tunneldiepte terug naar de uitgang korter is dan de afstand van het spook naar die uitgang:
  `dist(me, f) + depth + 1 < dist(spook, gate) + margin`. Anders negeren we die stip.
- **Reden 3 — Geen vluchtweg (`can_escape` / `two_ply_safety`):** Met `can_escape()` checken we via BFS of we vanaf het volgende vakje nog op tijd thuis of bij een capsule kunnen komen (`nk + 1 < ghost_arrival`). Lukt dat niet, dan krijgt die stap `-40000` straf. Staat een spook binnen `4` stappen, dan kijkt `two_ply_safety()` 2 ply vooruit tegen **alle** nabije spoken.

### Vraag B: *"Waarom valt jullie verdediger die Pacman niet aan als jullie verdediger wit/blauw (scared) is?"*
- Als onze verdediger `scaredTimer > 0` heeft en Pacman aanraakt, wordt hij zelf opgegeten en teruggezet op zijn startplek. Dan heeft de tegenstander vrij spel.
- Daarom krijgt afstand `<= 1` een straf van `-60000` en houdt hij bewust **2 tot 3 stappen afstand** (`desired = 3`, of `2` als de timer bijna afloopt `<= 2`). Zodra de timer op `0` springt, staat hij er direct naast en pakt hij de indringer meteen (`+60000`).

### Vraag C: *"Waarom loopt jullie verdediger ineens naar een plek waar helemaal geen Pacman zichtbaar is?"*
- Twee mogelijke triggers in `TeamBlackboard`:
  1. **Exact voedsel-alarm:** Er verdween net een stip op onze helft (`eaten = prev_food - cur_def_food`). Dan weten we 100% zeker dat de vijandige Pacman op dat vakje stond en zetten we zijn kansverdeling (`b.p`) en `alarm_pos` direct op die plek.
  2. **Bayesiaanse schatting (`hidden_invaders`):** Als er geen stip verdween maar `st.isPacman` wel `True` is, loopt de verdediger naar `beliefs[o].best()` — het vakje met de hoogste kans volgens de sonar-afstanden en onze zichtlijnen.

### Vraag D: *"Waarom vallen jullie ineens met TWEE Pacmans tegelijk aan?"*
- Dat is de rol **`SUPPORT_ATTACK`** in `get_role()`: als er **geen** indringer op onze helft is én het veilig is (bijv. een vijand is net opgegeten en moet teruglopen vanaf zijn startplek, beide vijanden staan `>= 11` stappen van de grens, tegenstanders zijn bang door een capsule, of we staan achter met weinig tijd), dan blijft onze verdediger niet nutteloos wachten maar helpt hij mee stippen rapen.
- Zodra ze allebei aanvallen, splitst `candidate_food` de stippen op afstand (`dist(me, f) <= dist(mate, f)`), zodat ze niet achter dezelfde stip aan lopen. Zodra een vijand onze helft oploopt (`isPacman`), schakelt hij direct terug naar `DEFEND`.

### Vraag E: *"Hoe voorkomen jullie dat Pacman vast blijft trillen bij een bewaakte grensovergang?"*
- Als we zonder buit (`carrying == 0`) minstens 8 beurten op hoogstens 3 dezelfde vakjes blijven hangen (`len(set(self.history)) <= 3`) terwijl er een actief spook binnen 6 stappen staat, kiest de agent een **`flank_target`** (voor 14 beurten):
  `max(border_crossings, key = 2 * dist(grens, spook) - min(dist(me, grens), 12))`.
- Zo kiest hij een onbewaakte grensovergang ver van het spook, maar wel de dichtstbijzijnde veilige ingang voor ons. Daarnaast geven we een kleine straf op direct omkeren (`-12`) en op terugstappen naar `history[-2]` (`-8`).

### Vraag F: *"Waarom gebruiken jullie multi-source BFS + Beam Search in plaats van A* of volledige Minimax?"*
- Volledige Minimax met 4 agents en onzichtbare vijanden ontploft in rekentijd (ver boven de 1 seconde limiet op de Raspberry Pi).
- Losse A* (zoals in onze eerdere `VanguardTeamV2`) plant maar één pad naar één losse stip en zag niet altijd insluiting door 2 spoken tegelijk.
- Met **multi-source BFS** + **Beam Search (`beam_food_target`, breedte 5, diepte 4)** plannen we in ~1 milliseconde (`0,67 - 1,77 ms` gem. per zet) een heel rondje van 4 stippen dat ook dicht bij onze eigen grens eindigt (`N_food / (1 + d_route + d_home)`), terwijl `can_escape()` en onze lokale **2-ply Minimax (`two_ply_safety`)** garanderen dat we nooit een valstrik in lopen.
