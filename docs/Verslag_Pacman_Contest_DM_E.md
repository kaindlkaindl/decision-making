# Technisch Verslag: Pacman Capture The Flag

**Vak:** Decision Making, Minor Autonome Systemen HvA / UvA  
**Opdracht:** DM-E Rapport  
**Team:** Team Vanguard V2  
**Auteur:** Matin  
**Mede-auteur van de code:** Gabriel  
**Datum:** 30 november 2026  
**Python-versie:** >= 3.14

---

## 1. Probleemdefinitie

Bij Pacman Capture The Flag spelen twee teams van twee agents tegen elkaar op een doolhof. Rood speelt links en blauw speelt rechts. Op de eigen helft is een agent een geest die verdedigt. Zodra hij naar de andere helft loopt, wordt hij een Pacman die stippen eet. Een potje duurt maximaal 1200 zetten. Het stopt eerder als een team bijna alle stippen van de tegenstander heeft binnengehaald.

Het is een spel met vier agents, waarbij de agents niet alles kunnen zien. Dat levert vier problemen op:

1. **Beperkt zicht:** Een tegenstander zien we alleen binnen 5 stappen. Verder weg krijgen we alleen een afstand met ruis van maximaal 6 stappen.
2. **Pas punten bij thuiskomst:** Gegeten stippen tellen pas mee als Pacman terug is op de eigen helft. Wordt hij eerder gepakt, dan is alles kwijt.
3. **Doolhof en capsules:** In doodlopende gangen kun je klemgezet worden. Een capsule maakt de geesten van de tegenstander 40 beurten lang bang. Een bange geest die Pacman aanraakt, begint weer op de startplek.
4. **Tijdslimiet:** Elke zet mag maximaal 1 seconde duren op de Raspberry Pi. De opstart mag 15 seconden duren.

---

## 2. Keuze van de methode

We hebben de technieken uit de vier lesmodules Search, Multi-Agent, Probabilistiek en Reinforcement Learning vergeleken:

| Methode | Voordeel | Nadeel | Keuze |
| :--- | :--- | :--- | :--- |
| **Minimax / Expectimax** | Houdt rekening met de zetten van de tegenstander. | Met vier agents groeit de zoekboom te snel. Verder dan 5 stappen is de positie ook onbekend. | Niet gekozen |
| **MDP / Q-learning** | Leert zelf een beleid uit beloningen. | De toestandsruimte is te groot en wisselt per kaart. | Niet gekozen |
| **Bayesiaanse filtering** | Schat de positie van tegenstanders buiten 5 stappen uit ruismetingen. | Kost extra rekentijd per zet op elke cel en voegt minder toe zolang het voedsel-alarm indringers meldt. | Niet gekozen |
| **Lineaire heuristiek** | Snel en eenvoudig via gewichten. | Blijft hangen bij gelijke scores. | Alleen als tegenstander |
| **Toestandsmachine met A* en doodlopende gangen** | Snel, loopt om geesten heen en volgt vaste, controleerbare regels. | Houdt geen kansverdeling bij voor tegenstanders buiten beeld. | **Gekozen** |

We kozen voor een rolgescheiden toestandsmachine met A*. Een aanvaller haalt stippen en een verdediger beschermt onze helft.

De eerste versies keken maar één stap vooruit. Die liepen vast zodra een geest de kortste route blokkeerde. In versie 2 hebben we dat vervangen door A* met extra kosten rond geesten en in doodlopende gangen. Pacman kiest zo zelf een veilige omweg terwijl elke beslissing direct volgt uit de huidige toestand en de berekende padkosten.

---

## 3. Uitleg van de code

De code staat in `eindopdracht/myTeam.py`. Het bestand heeft drie klassen: `VanguardBaseAgent`, `VanguardOffenseAgent` en `VanguardDefenseAgent`.

### 3.1 Basis en A*

Aan het begin van het spel bepaalt elke agent de grens, de gangen over de grens en de buren van elk vakje. Daarna zoekt `_find_dead_ends` alle doodlopende gangen. Dat gaat door steeds vakjes weg te halen die nog maar één buur hebben. Wat zo wegvalt, is een doodlopende gang.

Sommige kaarten hebben stukken die door muren zijn afgesloten. Met `is_reachable` laten we doelen in zo'n stuk links liggen.

`astar_action` zoekt de goedkoopste route naar een bereikbaar doel in `T`. De functie gebruikt deze formules:

```text
f(n)  = g(n) + h(n)
g(n') = g(n) + 1.0 + danger_costs(n')
h(n)  = min_{t in T} getMazeDistance(n, t)
```

Hier is `g` de totale kost tot vakje `n`. Een stap naar een volgend vakje `n'` kost altijd 1 plus de gevaarkosten. De schatting `h` is de kortste afstand in het doolhof naar het dichtstbijzijnde doel. Gevaarkosten zijn altijd 0 of hoger, dus elke echte stap kost minstens 1. Daardoor is de schatting `h` nooit hoger dan de echte resterende kosten en vindt A* altijd het goedkoopste pad.

### 3.2 Aanvaller

De aanvaller maakt eerst een kaart met gevaarkosten. Een zichtbare geest krijgt 1000 op zijn eigen vakje, 200 op de vakjes ernaast en 30 twee stappen verder. Is een geest binnen 6 stappen, dan krijgen ook alle doodlopende gangen 80 extra.

De aanvaller heeft drie toestanden:

1. **Terugkeren:** Hij gaat naar huis als hij 3 stippen of meer draagt, als hij een stip draagt en een geest binnen 4 stappen is, als er nog maar 2 stippen over zijn of als de tijd bijna op is. Hij kiest dan de veiligste doorgang.
2. **Capsule:** Als een geest binnen 6 stappen is en de capsule dichterbij ligt dan de geest, gaat hij naar de capsule.
3. **Verzamelen:** In alle andere gevallen gaat hij naar de dichtstbijzijnde stip.

Kan de aanvaller door muren niet bij stippen komen, maar wel bij capsules, dan pakt hij die capsules. Dit gebeurt op `bowlingCapture`.

### 3.3 Verdediger

Bij de start kijkt de verdediger of de aanvaller bij vijandelijke stippen kan komen. Daarna kiest hij elke zet de eerste regel die past:

1. **Indringer pakken:** Zit er een Pacman van de tegenstander op onze helft in beeld, dan loopt de verdediger daar met A* achteraan. Is de verdediger zelf bang, dan houdt hij 2 tot 3 stappen afstand. Zo wordt hij niet opgegeten.
2. **Aanvallen:** Kan de aanvaller geen stippen bereiken, dan valt de verdediger aan als er geen indringer is.
3. **Alarm:** Verdwijnt er een stip van onze helft zonder dat we het zien, dan loopt hij naar die plek.
4. **Wachten:** Anders staat hij bij de middelste doorgang over de grens.

---

## 4. Resultaten

Alle tests zijn gedraaid met Python 3.14.3 en `benchmark.py --swap -c`. Elk team speelt per kaart zowel rood als blauw. Crashes en te trage zetten worden meegeteld. Alle tijden zijn gemeten over alle 20 potjes per hoofdkaart.

### 4.1 Versie 2 op de vijf hoofdkaarten tegen `baselineTeam`

| Kaart | Potjes | W - L - G | Winst | Gem. score | Min / Max | Max. starttijd | Gem. tijd / zet | Max. tijd / zet |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `defaultCapture` | 20 | 20 - 0 - 0 | 100,0% | +10,95 | +7 / +18 | 79,3 ms | 0,16 ms | 5,76 ms |
| `alleyCapture` | 20 | 20 - 0 - 0 | 100,0% | +6,35 | +3 / +11 | 68,0 ms | 0,16 ms | 2,64 ms |
| `officeCapture` | 20 | 20 - 0 - 0 | 100,0% | +26,40 | +14 / +38 | 266,0 ms | 0,24 ms | 1,54 ms |
| `distantCapture` | 20 | 20 - 0 - 0 | 100,0% | +10,65 | +3 / +18 | 130,8 ms | 0,22 ms | 6,70 ms |
| `bloxCapture` | 20 | 20 - 0 - 0 | 100,0% | +26,00 | +10 / +37 | 39,7 ms | 0,14 ms | 0,97 ms |

W staat voor winst, L voor verlies en G voor gelijkspel.

### 4.2 Vergelijking van de drie iteraties

`FIXED_20` zijn alle 20 vaste kaarten met stippen. De lege testkaart `testCapture` hebben we weggelaten.

| Iteratie / Wedstrijd | Kaarten | Potjes | W - L - G | Winst | Gem. score | Gem. zetten | Crashes / Timeouts |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Iteratie 1: `heuristicTeam` tegen `baselineTeam` | `FIXED_20` | 40 | 28 - 4 - 8 | 70,0% | +15,80 | 1115,7 | 0 / 0 |
| Iteratie 2: `VanguardTeam` versie 1 tegen `baselineTeam` | `FIXED_20` | 40 | 36 - 0 - 4 | 90,0% | +13,22 | 1143,6 | 0 / 0 |
| **Iteratie 3: `VanguardTeamV2` tegen `baselineTeam`** | **`FIXED_20`** | **200** | **194 - 1 - 5** | **97,0%** | **+17,71** | **1096,2** | **0 / 0** |
| **Iteratie 3: `VanguardTeamV2` tegen `baselineTeam`** | **`RANDOM`** | **200** | **198 - 2 - 0** | **99,0%** | **+15,07** | **1197,2** | **0 / 0** |
| Iteratie 2: `VanguardTeam` versie 1 tegen `heuristicTeam` | `FIXED_20` | 40 | 10 - 5 - 25 | 25,0% | +2,67 | 1156,3 | 0 / 0 |
| **Iteratie 3: `VanguardTeamV2` tegen `heuristicTeam`** | **`FIXED_20`** | **40** | **27 - 6 - 7** | **67,5%** | **+4,12** | **1099,0** | **0 / 0** |
| **Iteratie 3: `VanguardTeamV2` tegen `heuristicTeam`** | **`RANDOM`** | **40** | **29 - 5 - 6** | **72,5%** | **+4,17** | **1200,0** | **0 / 0** |

### 4.3 Wat we zien

De opstart duurt hooguit 0,27 seconde en een zet duurt gemiddeld 0,14 tot 0,24 milliseconde. De langste zet over alle 100 hoofdkaart-potjes duurde 6,70 milliseconde. Dat is ver onder de limiet van 1 seconde.

Versie 2 wint op alle vijf hoofdkaarten elk potje. Over 400 potjes tegen `baselineTeam` is de winst 98,0%, zonder crashes of timeouts.

Het grootste verschil met versie 1 zien we tegen `heuristicTeam`. Versie 1 speelde 25 van de 40 potjes gelijk. Versie 2 wint 67,5% op de vaste kaarten en 72,5% op willekeurige kaarten.

---

## 5. Analyse van het gedrag

De scores komen direct uit de keuzes in de code. In figuur 1 op `defaultCapture` staat de score al op 3 en steekt de gele aanvaller via het midden opnieuw de grens over, terwijl de oranje verdediger direct naast hem de grens bewaakt.

De aanvaller gaat al terug naar huis bij 3 stippen. Hij scoort daardoor vaak kleine aantallen voordat een verdediger hem inhaalt. In figuur 2 op `bloxCapture` staat de score op `TIME: 900` al op 13; beide rode agents zijn terug op eigen helft, waarbij de bovenste agent net heeft gescoord en de onderste het midden bewaakt.

Op `officeCapture` in figuur 3 liep versie 1 vaak vast in een kamer. In versie 2 krijgen doodlopende gangen extra kosten zodra er gevaar is. Op het plaatje blijft de gele Pacman in de open middengang buiten de diepe kamers, terwijl de oranje verdediger in het midden de doorgang bewaakt.

Is onze eigen verdediger bang, dan houdt hij 2 tot 3 stappen afstand. Zo wordt hij niet opgegeten, hoeft hij niet terug naar de startplek en blijft onze helft verdedigd. Op `bowlingCapture` pakt de aanvaller de capsules in zijn eigen stuk en haalt de verdediger de stippen op.

---

## 6. Testruns

We hebben drie ontwikkelstappen getest:

1. `heuristicTeam.py`: iteratie 1 met gewogen regels, ook gebruikt als tegenstander.
2. `VanguardTeam.py`: iteratie 2, toestandsmachine zonder A* en zonder doodlopende gangen.
3. `VanguardTeamV2.py` en `myTeam.py`: iteratie 3 met A*, doodlopende gangen en het overnemen van de aanval op gescheiden kaarten.

### 6.1 Screenshots van `VanguardTeamV2`

![Testrun 1 op defaultCapture](screenshots/run1_vanguard_defaultCapture.png)
*Figuur 1: `VanguardTeamV2` in het rood tegen `baselineTeam` in het blauw op `defaultCapture` bij `TIME: 940` en `SCORE: 3`.*

![Testrun 2 op bloxCapture](screenshots/run2_vanguard_bloxCapture.png)
*Figuur 2: `VanguardTeamV2` in het rood tegen `baselineTeam` in het blauw op `bloxCapture` bij `TIME: 900` en `SCORE: 13`.*

![Testrun 3 op officeCapture](screenshots/run3_vanguard_officeCapture.png)
*Figuur 3: `VanguardTeamV2` in het rood tegen `baselineTeam` in het blauw op `officeCapture` bij `TIME: 920` en `SCORE: 3`.*

---

## 7. Bronnen

- DeNero, J., & Klein, D., 2014. *The Pac-Man Projects: Multi-Agent Capture the Flag*. University of California, Berkeley. https://inst.eecs.berkeley.edu/~cs188/
- Hart, P. E., Nilsson, N. J., & Raphael, B., 1968. A formal basis for the heuristic determination of minimum cost paths. *IEEE Transactions on Systems Science and Cybernetics*, 4, 100–107. https://doi.org/10.1109/TSSC.1968.300136
- Hogeschool van Amsterdam & Universiteit van Amsterdam, 2026. *Decision Making: Contest handleiding en Pacman Capture The Flag template*. Minor Autonome Systemen.
- Russell, S., & Norvig, P., 2020. *Artificial Intelligence: A Modern Approach*. Pearson.
