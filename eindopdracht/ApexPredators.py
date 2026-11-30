# myTeam.py
# ---------
# Licensing Information:  You are free to use or extend these projects for
# educational purposes provided that (1) you do not distribute or publish
# solutions, (2) you retain this notice, and (3) you provide clear
# attribution to UC Berkeley, including a link to http://ai.berkeley.edu.
#
# Attribution Information: The Pacman AI projects were developed at UC Berkeley.
# The core projects and autograders were primarily created by John DeNero
# (denero@cs.berkeley.edu) and Dan Klein (klein@cs.berkeley.edu).
# Student side autograding was added by Brad Miller, Nick Hay, and
# Pieter Abbeel (pabbeel@cs.berkeley.edu).

"""
myTeam.py / ApexPredators.py
----------------------------
Team: ApexPredators (Matin & Gabriel)
Vak: Decision Making (Minor Autonome Systemen) - HvA / UvA

Architectuur (Iteratie 3 - Geavanceerde Multi-Agent Compositie):

1. Topologische Doolhofanalyse (MazeAnalyzer)
   Eenmalig bij de start van het spel analyseren we de graaf van vrije cellen
   en snoeien we iteratief alle doodlopende gangen (cul-de-sac pruning). Van
   elke doodlopende cel bewaren we de toegangspoort (gate) en de diepte (depth).
   Zowel de aanvaller (vermijden van vallen) als de verdediger (opsluiten van
   indringers bij de poort) gebruikt deze topologie.

2. Gedeelde Bayesiaanse Toestandsschatting (BeliefTracker & TeamBlackboard)
   Buiten zichtbereik (Manhattan > 5) houden beide agents gezamenlijk een
   discrete kansverdeling B_i(s) bij per tegenstander. Elke beurt fuseren we:
   (a) tijdspropagatie voor vijanden die bewogen hebben,
   (b) helft-filtering op isPacman (eigen helft vs. vijandelijke helft),
   (c) negatieve zichtlijn-waarnemingen (niet binnen afstand 5 van ons team),
   (d) de sonar-afstandsmeting getDistanceProb,
   (e) exacte voedselverdwijning gekoppeld aan numCarrying en respawn-detectie.

3. Veilige Padplanning, 2-ply Minimax & Proactieve Flankering
   Op vijandelijk terrein plannen we met snelle multi-source afstandvelden rond
   spoken, gecombineerd met een real-time ontsnappingstest (can_escape) en een
   lokale 2-ply Minimax-lookahead zodra een actieve geest binnen 4 stappen is.
   Bij geblokkeerde grensovergangen kiest de aanvaller proactief een vrije
   flank-overgang met gunstige voedselclusters.

4. Dynamische Teamcoordinatie, Centrale Patrouille & Onderschepping
   Via het gedeelde TeamBlackboard wisselen de agents naadloos van rol,
   helpt een vrije aanvaller bij dubbele vijandelijke inbraken (2v2), keert
   SUPPORT_ATTACK vroegtijdig terug bij naderend gevaar, en patrouilleert de
   verdediger op centrale minimax-knooppunten die alle ingangen snel dekken.
"""

from __future__ import annotations

import heapq
import os
import random
from collections import deque
from typing import Optional

from captureAgents import CaptureAgent
from game import Directions
from util import manhattanDistance

DIRS = [
    (Directions.NORTH, (0, 1)),
    (Directions.SOUTH, (0, -1)),
    (Directions.EAST, (1, 0)),
    (Directions.WEST, (-1, 0)),
]
DELTA_MAP = dict(DIRS)

SIGHT = 5            # exact zichtbereik in Manhattan-afstand
BLOCK = 1000.0       # blokkadekost voor direct dodelijke vakjes


def _ipos(pos) -> tuple[int, int]:
    """Zet een positie veilig om naar een integer grid-tuple."""
    return (int(round(pos[0])), int(round(pos[1])))


#################
# Team creation #
#################

def createTeam(firstIndex: int,
               secondIndex: int,
               isRed: bool,
               first: str = 'OffensiveAgent',
               second: str = 'DefensiveAgent',
               **kwargs) -> list[CaptureAgent]:
    """Maakt het team met een gedeeld TeamBlackboard voor kennis en rollen."""
    board = TeamBlackboard(isRed)
    cls1 = globals().get(first, OffensiveAgent)
    cls2 = globals().get(second, DefensiveAgent)
    return [cls1(firstIndex, board), cls2(secondIndex, board)]


###################
# Maze analysis   #
###################

class MazeAnalyzer:
    """
    Eenmalige topologische doolhofanalyse en snelle graafzoekmethoden.

    - cells / nbrs: vrije cellen en hun directe buren.
    - gate / depth: voor elke cel in een doodlopende gang bewaren we de
      ingang op het hoofdnetwerk (gate) en het aantal stappen tot die ingang.
    - bfs / dijkstra: ongewogen multi-source BFS en gewogen kortste paden.
    """

    def __init__(self, walls):
        self.width = walls.width
        self.height = walls.height
        self.walls = walls
        self.cells = [
            (x, y)
            for x in range(self.width)
            for y in range(self.height)
            if not walls[x][y]
        ]
        cellset = set(self.cells)
        self.nbrs: dict[tuple[int, int], list[tuple[int, int]]] = {
            (x, y): [
                (x + dx, y + dy)
                for _, (dx, dy) in DIRS
                if (x + dx, y + dy) in cellset
            ]
            for (x, y) in self.cells
        }
        self.gate: dict[tuple[int, int], tuple[int, int]] = {}
        self.depth: dict[tuple[int, int], int] = {}
        self._prune()

    def _prune(self):
        alive = set(self.cells)
        deg = {c: len(self.nbrs[c]) for c in self.cells}
        stack = [c for c in self.cells if deg[c] <= 1]
        parent = {}
        while stack:
            c = stack.pop()
            if c not in alive:
                continue
            alive.discard(c)
            live = [n for n in self.nbrs[c] if n in alive]
            if live:
                p = live[0]
                parent[c] = p
                deg[p] -= 1
                if deg[p] <= 1:
                    stack.append(p)

        for c in parent:
            cur, d = c, 0
            seen = 0
            while cur in parent and seen < 500:
                cur = parent[cur]
                d += 1
                seen += 1
            if cur in alive:
                self.gate[c] = cur
                self.depth[c] = d

    def bfs(self, starts, blocked=(), max_dist: Optional[int] = None) -> dict[tuple[int, int], int]:
        """Multi-source BFS voor exacte doolhofafstanden zonder geblokkeerde vakjes."""
        blocked_set = blocked if isinstance(blocked, set) else set(blocked)
        dist: dict[tuple[int, int], int] = {}
        q = deque()
        for s in starts:
            if s not in blocked_set and s not in dist:
                dist[s] = 0
                q.append(s)
        while q:
            cur = q.popleft()
            d = dist[cur]
            if max_dist is not None and d >= max_dist:
                continue
            for n in self.nbrs.get(cur, ()):
                if n not in blocked_set and n not in dist:
                    dist[n] = d + 1
                    q.append(n)
        return dist

    def dijkstra(self, start: tuple[int, int], extra_cost: dict[tuple[int, int], float]):
        """Kortste route met stapkost 1.0 + dynamische gevarenkosten per vakje."""
        dist = {start: 0.0}
        prev = {}
        heap = [(0.0, start)]
        while heap:
            d, c = heapq.heappop(heap)
            if d > dist.get(c, 1e18):
                continue
            for n in self.nbrs[c]:
                nd = d + 1.0 + extra_cost.get(n, 0.0)
                if nd < dist.get(n, 1e18):
                    dist[n] = nd
                    prev[n] = c
                    heapq.heappush(heap, (nd, n))
        return dist, prev


###################
# Belief tracker  #
###################

class BeliefTracker:
    """
    Discrete Bayesiaanse kansverdeling B(s) over de positie van een vijand.
    Combineert bewegingspropagatie, helft-filtering (isPacman), zichtlijnen en sonar.
    """

    def __init__(self, maze: MazeAnalyzer, start: tuple[int, int]):
        self.maze = maze
        self.start = start
        self.p: dict[tuple[int, int], float] = {start: 1.0}

    def set_point(self, s: tuple[int, int]):
        self.p = {s: 1.0}

    def elapse(self):
        nxt: dict[tuple[int, int], float] = {}
        for s, pr in self.p.items():
            nbrs = self.maze.nbrs.get(s, ())
            stay = pr / (len(nbrs) + 1) * 0.25
            nxt[s] = nxt.get(s, 0.0) + stay
            step = (pr - stay) / max(1, len(nbrs))
            for n in nbrs:
                nxt[n] = nxt.get(n, 0.0) + step
        self.p = nxt

    def observe(self,
                visible_pos,
                my_pos: tuple[int, int],
                team_positions: list[tuple[int, int]],
                noisy: Optional[int],
                valid_cells: set[tuple[int, int]],
                gameState):
        if visible_pos is not None:
            self.p = {_ipos(visible_pos): 1.0}
            return

        def out_of_sight(s: tuple[int, int]) -> bool:
            return all(manhattanDistance(tp, s) > SIGHT for tp in team_positions)

        def likelihood(s: tuple[int, int]) -> float:
            if noisy is None:
                return 1.0
            return gameState.getDistanceProb(manhattanDistance(my_pos, s), noisy)

        filtered = {}
        for s, pr in self.p.items():
            if s in valid_cells and out_of_sight(s):
                w = pr * likelihood(s)
                if w > 0.0:
                    filtered[s] = w

        if not filtered:
            cands = [s for s in valid_cells if out_of_sight(s)] or list(valid_cells)
            for s in cands:
                w = likelihood(s)
                if w > 0.0:
                    filtered[s] = w
            if not filtered:
                filtered = {s: 1.0 for s in cands}

        total = sum(filtered.values())
        self.p = {s: v / total for s, v in filtered.items()}

    def best(self) -> tuple[tuple[int, int], float]:
        s = max(self.p, key=self.p.get)
        return s, self.p[s]


############################
# Shared Team Blackboard   #
############################

class TeamBlackboard:
    """
    Gedeeld geheugen voor beide teamgenoten:
    - Topologie, grenzen, minimax-patrouillepunten en grensafstanden.
    - Gezamenlijke Bayesiaanse beliefs inclusief kill/respawn- en voedseldetectie.
    - Dynamische rolverdeling (ATTACK, SUPPORT_ATTACK, DEFEND).
    """

    def __init__(self, is_red: bool):
        self.is_red = is_red
        self._walls = None
        self._registered: set[int] = set()
        self.maze: Optional[MazeAnalyzer] = None
        self.width = 0
        self.height = 0
        self.mid_x = 0
        self.home_x = 0
        self.enemy_x = 0
        self.home_cells: set[tuple[int, int]] = set()
        self.enemy_cells: set[tuple[int, int]] = set()
        self.border_crossings: list[tuple[int, int]] = []
        self.border_set: set[tuple[int, int]] = set()
        self.dist_to_home: dict[tuple[int, int], int] = {}
        self.patrol_spots: list[tuple[int, int]] = []
        self.max_border_dist: dict[tuple[int, int], int] = {}
        self._reset_match_state()

    def _reset_match_state(self):
        self.beliefs: dict[int, BeliefTracker] = {}
        self.opp_starts: dict[int, tuple[int, int]] = {}
        self.was_pacman: dict[int, bool] = {}
        self.prev_carrying: dict[int, int] = {}
        self.prev_returned: dict[int, int] = {}
        self.prev_scared: dict[int, int] = {}
        self.respawn_timer: dict[int, int] = {}
        self.prev_def_food: Optional[set[tuple[int, int]]] = None
        self.start_timeleft = 1200
        self.last_timeleft: Optional[int] = None
        self.attacker_idx: Optional[int] = None
        self.defender_idx: Optional[int] = None
        self.alarm_pos: Optional[tuple[int, int]] = None
        self.alarm_age = 999

    def register_agent(self, gameState, agent: CaptureAgent):
        if agent.index in self._registered:
            self._registered.clear()
            self._reset_match_state()
        self._registered.add(agent.index)

        self.is_red = agent.red
        walls = gameState.getWalls()
        if self._walls != walls:
            self._walls = walls
            self.maze = MazeAnalyzer(walls)
            self.width = walls.width
            self.height = walls.height
            self.mid_x = self.width // 2
            self.home_x = (self.mid_x - 1) if self.is_red else self.mid_x
            self.enemy_x = self.mid_x if self.is_red else (self.mid_x - 1)

            self.home_cells = {
                c for c in self.maze.cells
                if (c[0] < self.mid_x) == self.is_red
            }
            self.enemy_cells = set(self.maze.cells) - self.home_cells

            crossings = [
                (self.home_x, y)
                for y in range(self.height)
                if not walls[self.home_x][y] and not walls[self.enemy_x][y]
            ]
            if not crossings:
                crossings = [
                    (self.home_x, y)
                    for y in range(self.height)
                    if not walls[self.home_x][y]
                ]

            # Filter grensvakjes die enkel bij een geisoleerde startgang horen (bijv. gekantelde layouts)
            def_food_init = set(agent.getFoodYouAreDefending(gameState).asList())
            if def_food_init:
                food_home_reach = self.maze.bfs(def_food_init, blocked=self.enemy_cells)
                connected_crossings = [c for c in crossings if c in food_home_reach]
                if connected_crossings:
                    crossings = connected_crossings

            crossings.sort(key=lambda b: b[1])
            self.border_crossings = crossings
            self.border_set = set(crossings)
            self.dist_to_home = self.maze.bfs(self.border_crossings)

            home_connected = self.maze.bfs(self.border_crossings, blocked=self.enemy_cells)
            spots = [
                c for c in home_connected
                if c not in self.maze.gate and 1 <= home_connected[c] <= 5
            ]
            self.patrol_spots = spots or list(self.border_crossings)

            # Minimax-grensdekking: voor elk patrouillepunt de maximale reistijd tot alle open grensingangen
            self.max_border_dist = {s: 0 for s in self.patrol_spots}
            for b in self.border_crossings:
                b_map = self.maze.bfs([b], blocked=self.enemy_cells)
                for s in self.patrol_spots:
                    d_sb = b_map.get(s, 99)
                    if d_sb > self.max_border_dist[s]:
                        self.max_border_dist[s] = d_sb

        if self.attacker_idx is None:
            team = agent.getTeam(gameState)
            self.attacker_idx, self.defender_idx = team[0], team[1]
            self.start_timeleft = getattr(gameState.data, 'timeleft', 1200)
            self.prev_def_food = set(agent.getFoodYouAreDefending(gameState).asList())
            for o in agent.getOpponents(gameState):
                start = _ipos(gameState.getInitialAgentPosition(o))
                self.opp_starts[o] = start
                self.beliefs[o] = BeliefTracker(self.maze, start)
                self.was_pacman[o] = False
                self.prev_carrying[o] = 0
                self.prev_returned[o] = 0
                self.prev_scared[o] = 0
                self.respawn_timer[o] = 0

    def update(self, gameState, agent: CaptureAgent):
        timeleft = getattr(gameState.data, 'timeleft', 1200)
        cur_def_food = set(agent.getFoodYouAreDefending(gameState).asList())
        prev_food = self.prev_def_food
        eaten = (prev_food - cur_def_food) if prev_food is not None else set()
        food_returned_to_board = bool(cur_def_food - prev_food) if prev_food is not None else False
        self.prev_def_food = cur_def_food

        opponents = agent.getOpponents(gameState)
        team_positions = [
            _ipos(p) for i in agent.getTeam(gameState)
            if (p := gameState.getAgentPosition(i)) is not None
        ]
        my_pos = _ipos(gameState.getAgentPosition(agent.index))
        noisy_all = gameState.getAgentDistances()

        if self.last_timeleft is None and timeleft >= self.start_timeleft:
            moved_opps: set[int] = set()
        elif self.last_timeleft is None or self.last_timeleft - timeleft <= 2:
            moved_opps = {(agent.index - 1) % 4}
        else:
            moved_opps = set(opponents)
        self.last_timeleft = timeleft

        if eaten:
            self.alarm_pos = next(iter(eaten))
            self.alarm_age = 0
        else:
            self.alarm_age += 1

        pac_count = sum(1 for o in opponents if gameState.getAgentState(o).isPacman)

        for o in opponents:
            st = gameState.getAgentState(o)
            vis = gameState.getAgentPosition(o)
            start = self.opp_starts[o]
            b = self.beliefs[o]

            # 1. Detecteer eliminatie (Pacman of bange Ghost opgegeten)
            respawned = False
            if self.was_pacman.get(o, False) and not st.isPacman:
                returned_gain = st.numReturned - self.prev_returned.get(o, 0)
                min_b_dist = min((self.dist_to_home.get(p, 99) for p in b.p), default=99)
                if returned_gain == 0 and (
                    food_returned_to_board or self.prev_carrying.get(o, 0) > 0 or min_b_dist > 1
                ):
                    respawned = True
            elif self.prev_scared.get(o, 0) > 2 and st.scaredTimer == 0:
                respawned = True

            if respawned:
                b.set_point(start)
                self.respawn_timer[o] = max(2, self.dist_to_home.get(start, 10) - 1)
            elif o in moved_opps and self.respawn_timer.get(o, 0) > 0:
                self.respawn_timer[o] -= 1

            carrying_gained = st.numCarrying > self.prev_carrying.get(o, 0)
            self.was_pacman[o] = st.isPacman
            self.prev_carrying[o] = st.numCarrying
            self.prev_returned[o] = st.numReturned
            self.prev_scared[o] = st.scaredTimer

            if vis is not None:
                b.set_point(_ipos(vis))
                continue

            if not respawned and o in moved_opps:
                b.elapse()

            valid_side = self.home_cells if st.isPacman else self.enemy_cells

            # 2. Exacte lokalisatie bij verdwenen verdedigd voedsel
            if eaten and st.isPacman and (carrying_gained or pac_count == 1):
                valid_eaten = [ep for ep in eaten if ep in valid_side]
                if valid_eaten:
                    w_sum = float(len(valid_eaten))
                    b.p = {ep: 1.0 / w_sum for ep in valid_eaten}
                    continue

            noisy = noisy_all[o] if noisy_all is not None else None
            b.observe(None, my_pos, team_positions, noisy, valid_side, gameState)

        self._update_role_swap(gameState, agent)

    def est_opp_pos(self, opp: int, gameState) -> tuple[int, int]:
        vis = gameState.getAgentPosition(opp)
        if vis is not None:
            return _ipos(vis)
        return self.beliefs[opp].best()[0]

    def _update_role_swap(self, gameState, agent: CaptureAgent):
        if self.attacker_idx is None or self.defender_idx is None:
            return

        att_st = gameState.getAgentState(self.attacker_idx)
        def_st = gameState.getAgentState(self.defender_idx)
        att_p, def_p = att_st.getPosition(), def_st.getPosition()
        if att_p is None or def_p is None:
            return
        att_pos, def_pos = _ipos(att_p), _ipos(def_p)

        invaders = [
            self.est_opp_pos(o, gameState)
            for o in agent.getOpponents(gameState)
            if gameState.getAgentState(o).isPacman
        ]

        swap = False
        if invaders and att_st.isPacman and def_st.isPacman:
            att_cost = self.dist_to_home.get(att_pos, 99) + 0.5 * att_st.numCarrying
            def_cost = self.dist_to_home.get(def_pos, 99) + 0.5 * def_st.numCarrying
            swap = att_cost < def_cost
        elif def_st.isPacman and not att_st.isPacman:
            swap = True
        elif invaders and not att_st.isPacman and not def_st.isPacman:
            closest_inv = min(invaders, key=lambda ip: agent.getMazeDistance(att_pos, ip))
            swap = agent.getMazeDistance(att_pos, closest_inv) + 2 < agent.getMazeDistance(def_pos, closest_inv)
        elif not invaders and not att_st.isPacman and not def_st.isPacman:
            swap = self.dist_to_home.get(att_pos, 99) > self.dist_to_home.get(def_pos, 99) + 4

        if swap:
            self.attacker_idx, self.defender_idx = self.defender_idx, self.attacker_idx

    def get_role(self, agent_idx: int, gameState, agent: CaptureAgent) -> str:
        if agent_idx == self.attacker_idx:
            return 'ATTACK'

        opponents = agent.getOpponents(gameState)
        if any(gameState.getAgentState(o).isPacman for o in opponents):
            return 'DEFEND'

        score = agent.getScore(gameState)
        timeleft = getattr(gameState.data, 'timeleft', 1200)
        if score >= 8 and timeleft <= 220:
            return 'DEFEND'

        opp_dead = any(self.respawn_timer.get(o, 0) > 0 for o in opponents)
        both_deep = all(
            self.dist_to_home.get(self.est_opp_pos(o, gameState), 0) >= 11
            for o in opponents
        )

        att_st = gameState.getAgentState(self.attacker_idx)
        att_p = att_st.getPosition()
        chasing = []
        if att_st.isPacman and att_p is not None:
            att_pos = _ipos(att_p)
            chasing = [
                o for o in opponents
                if not gameState.getAgentState(o).isPacman
                and (gp := gameState.getAgentPosition(o)) is not None
                and agent.getMazeDistance(att_pos, _ipos(gp)) <= 5
            ]
        safe_distraction = bool(chasing) and all(
            self.dist_to_home.get(self.est_opp_pos(o, gameState), 0) >= 8
            for o in opponents if o not in chasing
        )

        def_st = gameState.getAgentState(self.defender_idx)
        food_left = len(agent.getFood(gameState).asList())
        all_opp_scared = all(gameState.getAgentState(o).scaredTimer > 6 for o in opponents)

        if (
            opp_dead
            or both_deep
            or safe_distraction
            or all_opp_scared
            or def_st.scaredTimer > 12
            or food_left <= 5
            or (score < 0 and timeleft <= 320)
        ):
            return 'SUPPORT_ATTACK'

        return 'DEFEND'


#####################
# Basis Agentklasse #
#####################

class ApexBaseAgent(CaptureAgent):
    """Gedeelde besluitvorming voor aanval, 2-ply Minimax, flankering en verdediging."""

    def __init__(self, index: int, board: Optional[TeamBlackboard] = None, timeForComputing: float = 0.1):
        super().__init__(index, timeForComputing)
        self.board = board if board is not None else TeamBlackboard(False)
        self.history: deque[tuple[int, int]] = deque(maxlen=10)
        self.flank_target: Optional[tuple[int, int]] = None
        self.flank_timer = 0

    def registerInitialState(self, gameState):
        super().registerInitialState(gameState)
        self.board.register_agent(gameState, self)
        self.history.clear()
        self.flank_target = None
        self.flank_timer = 0

    # ---------- hulpfuncties ----------

    def dist(self, a: tuple[int, int], b: tuple[int, int]) -> int:
        return self.getMazeDistance(_ipos(a), _ipos(b))

    def teammate_index(self, gameState) -> int:
        return next(i for i in self.getTeam(gameState) if i != self.index)

    def next_pos(self, pos: tuple[int, int], action: str) -> tuple[int, int]:
        dx, dy = DELTA_MAP.get(action, (0, 0))
        return (pos[0] + dx, pos[1] + dy)

    def safe_fallback(self, gameState) -> str:
        legal = gameState.getLegalActions(self.index)
        moving = [a for a in legal if a != Directions.STOP]
        return random.choice(moving) if moving else Directions.STOP

    def can_escape(self,
                   start: tuple[int, int],
                   ghost_arrival: dict[tuple[int, int], int],
                   capsule_set: set[tuple[int, int]]) -> bool:
        """
        Controleert via BFS of Pacman vanaf 'start' gegarandeerd onze eigen helft
        of een krachtcapsule kan bereiken voordat een zichtbare geest onderschept.
        """
        home_cells = self.board.home_cells
        if start in home_cells:
            return True
        if ghost_arrival.get(start, 999) <= 1:
            return False
        if start in capsule_set:
            return True

        q = deque([(start, 0)])
        visited = {start}
        nbrs = self.board.maze.nbrs
        while q:
            cur, k = q.popleft()
            nk = k + 1
            for n in nbrs.get(cur, ()):
                if n in visited:
                    continue
                if n in home_cells:
                    return True
                g_arr = ghost_arrival.get(n, 999)
                if n in capsule_set and nk < g_arr:
                    return True
                if nk + 1 < g_arr:
                    visited.add(n)
                    q.append((n, nk))
        return False

    def two_ply_safety(self,
                       nxt: tuple[int, int],
                       vis_active_ghosts: list[tuple[int, int]],
                       capsule_set: set[tuple[int, int]]) -> float:
        """
        Upgrade 1: Lokale 2-ply Minimax wanneer een actieve geest dichtbij is (<= 4).
        Simuleert de beste tegenzet van de dichtstbijzijnde geest(en) en checkt
        of Pacman in zijn vervolgzet nog kan ontsnappen of een capsule kan pakken.
        """
        nbrs = self.board.maze.nbrs
        home_cells = self.board.home_cells
        if nxt in home_cells or nxt in capsule_set:
            return 0.0

        close_ghosts = [g for g in vis_active_ghosts if self.dist(nxt, g) <= 4]
        if not close_ghosts:
            return 0.0

        # Worst-case 1-stap reactie van nabije spoken (stap zo dicht mogelijk naar nxt)
        worst_ghosts = []
        for g in close_ghosts:
            g_opts = [gn for gn in nbrs.get(g, ()) if gn in self.board.enemy_cells] + [g]
            best_g = min(g_opts, key=lambda gn: self.dist(gn, nxt))
            worst_ghosts.append(best_g)

        if any(self.dist(nxt, wg) == 0 for wg in worst_ghosts):
            return -50000.0

        # Kan Pacman vanaf nxt in 1 stap thuis/capsule halen of veilig verder lopen?
        pac_next_opts = nbrs.get(nxt, ())
        for n2 in pac_next_opts:
            if n2 in home_cells or n2 in capsule_set:
                return 0.0
            if any(self.dist(n2, wg) <= 1 for wg in worst_ghosts):
                continue
            if any(self.dist(n3, wg) > 1 for n3 in nbrs.get(n2, ()) for wg in worst_ghosts[:1]):
                return 0.0

        return -150.0

    # ---------- aanvallen ----------

    def attack(self, gameState, support_mode: bool = False, force_return: bool = False) -> str:
        board = self.board
        maze = board.maze
        me = _ipos(gameState.getAgentPosition(self.index))
        my_state = gameState.getAgentState(self.index)
        carrying = my_state.numCarrying
        timeleft = getattr(gameState.data, 'timeleft', 1200)

        actions = [a for a in gameState.getLegalActions(self.index) if a != Directions.STOP] or [Directions.STOP]

        food_list = self.getFood(gameState).asList()
        food_set = set(food_list)
        capsules = self.getCapsules(gameState)
        capsule_set = set(capsules)
        opponents = self.getOpponents(gameState)

        vis_active_ghosts: list[tuple[int, int]] = []
        vis_soon_ghosts: list[tuple[tuple[int, int], int]] = []
        vis_scared_ghosts: list[tuple[tuple[int, int], int]] = []
        vis_invaders: list[tuple[tuple[int, int], int]] = []
        opp_scared_timers: list[int] = []

        for o in opponents:
            st = gameState.getAgentState(o)
            pos = gameState.getAgentPosition(o)
            if not st.isPacman:
                opp_scared_timers.append(st.scaredTimer)
                if pos is not None:
                    gp = _ipos(pos)
                    if st.scaredTimer == 0:
                        vis_active_ghosts.append(gp)
                    elif st.scaredTimer <= 3:
                        vis_soon_ghosts.append((gp, st.scaredTimer))
                    else:
                        vis_scared_ghosts.append((gp, st.scaredTimer))
            elif pos is not None:
                vis_invaders.append((_ipos(pos), st.numCarrying))

        ghost_arrival = maze.bfs(vis_active_ghosts, max_dist=16) if vis_active_ghosts else {}
        for spos, stimer in vis_soon_ghosts:
            for p, d in maze.bfs([spos], max_dist=12).items():
                ghost_arrival[p] = min(d + stimer, ghost_arrival.get(p, 999))

        threat_ghosts = vis_active_ghosts + [p for p, _ in vis_soon_ghosts]
        min_ghost_dist = min((self.dist(me, gp) for gp in vis_active_ghosts), default=999)
        dist_home = board.dist_to_home.get(me, 0)

        # Upgrade 2: Proactieve flank-keuze vóórdat Pacman bij de grens vastloopt
        if carrying > 0 or (my_state.isPacman and dist_home >= 3):
            self.flank_target = None
            self.flank_timer = 0
        elif self.flank_timer > 0:
            self.flank_timer -= 1
            if self.flank_timer == 0 or me == self.flank_target:
                self.flank_target = None

        if self.flank_target is None and carrying == 0 and vis_active_ghosts and min_ghost_dist <= 6:
            if len(self.history) >= 8 and len(set(self.history)) <= 3:
                self.flank_target = max(
                    board.border_crossings,
                    key=lambda b: (
                        2.0 * min(self.dist(b, gp) for gp in vis_active_ghosts)
                        + min(self.dist(me, b), 12)
                    ),
                )
                self.flank_timer = 14

        # Bepaal of we direct moeten terugkeren om punten veilig te verzilveren
        min_food_dist = min((self.dist(me, f) for f in food_list), default=999)
        min_scared = min(opp_scared_timers, default=None)
        if board.width >= 38 and min_ghost_dist >= 8:
            map_scale_limit = 12 if not support_mode else 9
        else:
            map_scale_limit = 6 if len(maze.cells) < 300 else (7 if support_mode else 9)
        if min_scared is not None and min_scared > 10:
            map_scale_limit = 12

        must_return = force_return or (
            not food_list
            or (len(food_list) <= 2 and carrying > 0)
            or (carrying > 0 and timeleft <= dist_home * 4 + 16)
            or (carrying >= 1 and min_ghost_dist <= 2 and dist_home <= 3)
            or (carrying >= 3 and min_ghost_dist <= 3)
            or (carrying >= 5 and (min_ghost_dist <= 5 or (min_scared is not None and min_scared <= 4 and vis_scared_ghosts)))
            or (carrying >= 4 and dist_home <= 3 and min_food_dist > dist_home + 2)
            or (carrying >= map_scale_limit and len(food_list) > 2)
        )

        mate_idx = self.teammate_index(gameState)
        mate_raw = gameState.getAgentPosition(mate_idx)
        mate_pos = _ipos(mate_raw) if mate_raw is not None else None
        mate_state = gameState.getAgentState(mate_idx)

        candidate_food = list(food_list)
        if (support_mode or mate_state.isPacman) and mate_pos is not None and len(candidate_food) > 3:
            split = [
                f for f in candidate_food
                if self.dist(me, f) <= self.dist(mate_pos, f) + (1 if not support_mode else -1)
            ]
            if split:
                candidate_food = split

        est_ghosts = [
            board.est_opp_pos(o, gameState)
            for o in opponents
            if not gameState.getAgentState(o).isPacman and gameState.getAgentState(o).scaredTimer <= 3
        ]

        def is_safe_tunnel_food(f: tuple[int, int]) -> bool:
            if f not in maze.gate or not (threat_ghosts or (carrying >= 3 and est_ghosts)):
                return True
            ref_ghosts = threat_ghosts or est_ghosts
            gate = maze.gate[f]
            depth = maze.depth[f]
            g_to_gate = min(self.dist(gp, gate) for gp in ref_ghosts)
            margin = 0 if threat_ghosts else 2
            return self.dist(me, f) + depth + 1 < g_to_gate + margin

        if not must_return and candidate_food:
            safe_f = [f for f in candidate_food if is_safe_tunnel_food(f)]
            target_food_set = set(safe_f) if safe_f else (
                {f for f in candidate_food if f not in maze.gate} or set(candidate_food)
            )
        else:
            target_food_set = set(candidate_food)

        danger_cells = {p for p, gd in ghost_arrival.items() if p in board.enemy_cells and gd <= 1}
        home_bfs = maze.bfs(board.border_crossings, blocked=danger_cells)
        food_bfs = maze.bfs(target_food_set, blocked=danger_cells) if target_food_set else {}
        want_caps = bool(capsules) and not (min_scared is not None and min_scared > 10)
        cap_bfs = maze.bfs(capsule_set, blocked=danger_cells) if want_caps else {}

        rev_dir = Directions.REVERSE[my_state.configuration.direction]

        def score_action(action: str) -> float:
            nxt = self.next_pos(me, action)
            nxt_enemy = nxt in board.enemy_cells
            val = 0.0

            # 1. Overleving, ontsnappingsgarantie & 2-ply Minimax op vijandelijk terrein
            if nxt_enemy:
                g_arr = ghost_arrival.get(nxt, 999)
                if g_arr <= 1:
                    val -= 100000.0
                elif not self.can_escape(nxt, ghost_arrival, capsule_set):
                    val += -40000.0 + 50.0 * min(g_arr, 12) - 40.0 * board.dist_to_home.get(nxt, 0)
                else:
                    if vis_active_ghosts and min_ghost_dist <= 4:
                        val += self.two_ply_safety(nxt, vis_active_ghosts, capsule_set)
                    if g_arr == 2:
                        val -= 80.0
                    elif g_arr == 3:
                        val -= 15.0

            # 2. Eigen helft: pak zichtbare indringers opportunistisch mee
            if not nxt_enemy and vis_invaders:
                if my_state.scaredTimer > 0:
                    d_inv = min(self.dist(nxt, ip) for ip, _ in vis_invaders)
                    if d_inv <= 1:
                        val -= 100000.0
                    elif d_inv == 2:
                        val -= 5000.0
                elif not force_return:
                    for ip, ic in vis_invaders:
                        d_inv = self.dist(nxt, ip)
                        if d_inv == 0:
                            val += 12000.0 + 500.0 * ic
                        elif d_inv == 1 and carrying == 0:
                            val += 2400.0 + 200.0 * ic

            # 3. Voorkom stapelen op dezelfde cel op eigen helft
            if not nxt_enemy and mate_pos is not None and nxt == mate_pos:
                val -= 3.0

            # 4. Direct verzilveren bij grensoverschrijding met buit
            if my_state.isPacman and not nxt_enemy and carrying > 0:
                val += 22000.0 * carrying

            # 5. Doelnavigatie
            if must_return:
                if nxt in home_bfs:
                    val += -160.0 * home_bfs[nxt] + (40.0 if nxt in food_set else 0.0)
                elif nxt in cap_bfs:
                    val -= 120.0 * cap_bfs[nxt]
                else:
                    val += -160.0 * board.dist_to_home.get(nxt, 0) + 30.0 * min(ghost_arrival.get(nxt, 12), 12)
            else:
                if self.flank_target is not None:
                    val -= 120.0 * self.dist(nxt, self.flank_target)

                if want_caps:
                    if nxt in capsule_set:
                        val += 8200.0 if (min_ghost_dist <= 8 or not vis_scared_ghosts) else 2000.0
                    elif nxt in cap_bfs:
                        val -= (100.0 if min_ghost_dist <= 7 else 26.0) * cap_bfs[nxt]

                if nxt in food_set:
                    val += 1500.0 if nxt in target_food_set else 600.0

                if target_food_set:
                    if nxt in food_bfs:
                        val -= 19.0 * food_bfs[nxt]
                    else:
                        val -= 6.0 * min(self.dist(nxt, f) for f in target_food_set)

                    val += 18.0 * sum(1 for f in target_food_set if f != nxt and self.dist(nxt, f) <= 4)

                if any(nxt == gp and stimer >= 1 for gp, stimer in vis_scared_ghosts):
                    val += 55.0

            if action == rev_dir:
                val -= 12.0
            if len(self.history) >= 2 and nxt == self.history[-2]:
                val -= 8.0
            return val

        return max(actions, key=score_action)

    # ---------- verdedigen ----------

    def defend(self, gameState) -> str:
        my_state = gameState.getAgentState(self.index)
        if my_state.isPacman:
            return self.attack(gameState, force_return=True)

        board = self.board
        maze = board.maze
        me = _ipos(gameState.getAgentPosition(self.index))
        actions = list(gameState.getLegalActions(self.index))
        opponents = self.getOpponents(gameState)
        mate_raw = gameState.getAgentPosition(self.teammate_index(gameState))
        mate_pos = _ipos(mate_raw) if mate_raw is not None else None

        def_food = self.getFoodYouAreDefending(gameState).asList()
        def_caps = list(self.getCapsulesYouAreDefending(gameState))

        vis_invaders: list[tuple[tuple[int, int], int]] = []
        hidden_invaders: list[tuple[tuple[int, int], int]] = []
        approaching: list[tuple[int, int]] = []

        for o in opponents:
            st = gameState.getAgentState(o)
            pos = gameState.getAgentPosition(o)
            if st.isPacman:
                if pos is not None:
                    vis_invaders.append((_ipos(pos), st.numCarrying))
                else:
                    hidden_invaders.append((board.est_opp_pos(o, gameState), st.numCarrying))
            else:
                approaching.append(board.est_opp_pos(o, gameState))

        target: Optional[tuple[int, int]] = None
        if vis_invaders:
            inv_pos, inv_carry = max(
                vis_invaders,
                key=lambda ic: (1 if self.dist(me, ic[0]) <= 1 else 0, ic[1], -self.dist(me, ic[0])),
            )
            target = inv_pos

            if 1 <= my_state.scaredTimer <= 5 and inv_carry > 0:
                target = min(board.border_crossings, key=lambda b: self.dist(inv_pos, b))
            else:
                if def_caps and my_state.scaredTimer == 0:
                    near_cap = min(def_caps, key=lambda c: self.dist(inv_pos, c))
                    if self.dist(inv_pos, near_cap) <= 4 and self.dist(me, near_cap) <= self.dist(inv_pos, near_cap) and self.dist(me, inv_pos) > 2:
                        target = near_cap

                if target == inv_pos and inv_pos in maze.gate:
                    gate = maze.gate[inv_pos]
                    if gate in board.home_cells and me != gate:
                        d_me_gate = self.dist(me, gate)
                        d_inv_gate = self.dist(inv_pos, gate)
                        if d_me_gate <= d_inv_gate + 1 and d_me_gate < self.dist(me, inv_pos):
                            target = gate

                if target == inv_pos and inv_carry > 0:
                    home_from_inv = maze.bfs([inv_pos], blocked=board.enemy_cells)
                    reach_exits = [b for b in board.border_crossings if b in home_from_inv]
                    if reach_exits:
                        exit_b = min(reach_exits, key=lambda b: home_from_inv[b])
                        d_inv_exit = home_from_inv[exit_b]
                        d_me_exit = self.dist(me, exit_b)
                        if d_inv_exit <= 3 and d_me_exit <= d_inv_exit and self.dist(me, inv_pos) > 2:
                            target = exit_b

        elif hidden_invaders:
            target, _ = max(
                hidden_invaders,
                key=lambda ic: (ic[1], -self.dist(me, ic[0])),
            )

        elif board.alarm_pos is not None and board.alarm_age <= 12 and board.alarm_pos in board.home_cells:
            target = board.alarm_pos

        else:
            # Upgrade 4: Centrale knooppunt-patrouille met Minimax-grensdekking
            spots = [s for s in board.patrol_spots if s != mate_pos] or board.patrol_spots
            sampled_food = def_food[::max(1, len(def_food) // 8)] if def_food else []
            weighted_assets = sampled_food + def_caps * 2
            if weighted_assets and approaching:
                target = min(
                    spots,
                    key=lambda p: (
                        0.40 * min(self.dist(p, op) for op in approaching)
                        + 0.45 * (sum(self.dist(p, a) for a in weighted_assets) / len(weighted_assets))
                        + 0.18 * board.max_border_dist.get(p, 0)
                        + (0.35 if p in board.border_set else 0.0)
                    ),
                )
            elif weighted_assets:
                avg_y = sum(a[1] for a in weighted_assets) / len(weighted_assets)
                target = min(
                    spots,
                    key=lambda p: abs(p[1] - avg_y) + 0.25 * board.max_border_dist.get(p, 0),
                )
            else:
                target = min(spots, key=lambda p: board.max_border_dist.get(p, 0))

        if Directions.STOP in actions and len(actions) > 1 and (vis_invaders or me != target):
            actions.remove(Directions.STOP)

        target_home_dist = maze.bfs([target], blocked=board.enemy_cells) if target is not None else {}
        isolated_spawn = target is not None and me not in target_home_dist
        if isolated_spawn:
            vis_enemy_ghosts = {
                _ipos(p) for o in opponents
                if not gameState.getAgentState(o).isPacman
                and gameState.getAgentState(o).scaredTimer == 0
                and (p := gameState.getAgentPosition(o)) is not None
            }
            fallback_dist = maze.bfs([target], blocked=vis_enemy_ghosts)
        else:
            fallback_dist = {}

        rev_dir = Directions.REVERSE[my_state.configuration.direction]

        def score_def_action(action: str) -> float:
            nxt = self.next_pos(me, action)
            if nxt in board.enemy_cells and not isolated_spawn:
                return -100000.0

            val = 0.0
            if mate_pos is not None and nxt == mate_pos:
                val -= 3.0

            if isolated_spawn:
                t_dist = fallback_dist.get(nxt, self.dist(nxt, target) if target is not None else 0)
            else:
                t_dist = target_home_dist.get(nxt, self.dist(nxt, target) if target is not None else 0)

            if my_state.scaredTimer > 0:
                if vis_invaders:
                    min_d = min(self.dist(nxt, ip) for ip, _ in vis_invaders)
                    desired = 2 if my_state.scaredTimer <= 2 else 3
                    if min_d <= 1:
                        val -= 60000.0
                    else:
                        val -= 45.0 * abs(min_d - desired) + 12.0 * t_dist
                else:
                    val -= 12.0 * t_dist
            else:
                if vis_invaders:
                    if any(nxt == ip for ip, _ in vis_invaders):
                        val += 60000.0
                    val -= 150.0 * t_dist
                    val -= 20.0 * min(self.dist(nxt, ip) for ip, _ in vis_invaders)
                else:
                    val -= 32.0 * t_dist

            if action == rev_dir:
                val -= 8.0
            if action == Directions.STOP:
                val -= 2.0
            return val

        return max(actions, key=score_def_action)

    # ---------- centrale beurt-afhandeling ----------

    def act_by_role(self, gameState) -> str:
        me = _ipos(gameState.getAgentPosition(self.index))
        self.history.append(me)
        self.board.update(gameState, self)
        role = self.board.get_role(self.index, gameState, self)
        if role == 'DEFEND':
            return self.defend(gameState)
        return self.attack(gameState, support_mode=(role == 'SUPPORT_ATTACK'))


###################
# Agent-klassen   #
###################

class OffensiveAgent(ApexBaseAgent):
    """Primaire aanvaller (wisselt dynamisch via het gedeelde TeamBlackboard)."""

    def chooseAction(self, gameState):
        try:
            return self.act_by_role(gameState)
        except Exception:
            _debug_trace()
            return self.safe_fallback(gameState)


class DefensiveAgent(ApexBaseAgent):
    """Primaire verdediger (ondersteunt aanval zodra onze helft veilig is)."""

    def chooseAction(self, gameState):
        try:
            return self.act_by_role(gameState)
        except Exception:
            _debug_trace()
            return self.safe_fallback(gameState)


def _debug_trace():
    if os.environ.get('APEX_DEBUG'):
        import traceback
        traceback.print_exc()
