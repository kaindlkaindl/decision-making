"""Team Vanguard V2 voor Pacman Capture The Flag."""

from __future__ import annotations

import heapq
from captureAgents import CaptureAgent
from game import Directions


def createTeam(
    firstIndex: int,
    secondIndex: int,
    isRed: bool,
    first: str = "VanguardOffenseAgent",
    second: str = "VanguardDefenseAgent",
    **kwargs,
) -> list[CaptureAgent]:
    """Maakt een team aan met een vaste aanvaller en een vaste verdediger."""
    return [globals()[first](firstIndex), globals()[second](secondIndex)]


class VanguardBaseAgent(CaptureAgent):
    """Basis-agent met doolhofanalyse, grensdetectie en A*-navigatie."""

    def registerInitialState(self, gameState) -> None:
        """Initialiseert borddimensies, grensovergangen, buren en dead-ends."""
        super().registerInitialState(gameState)
        self.start = gameState.getAgentPosition(self.index)
        walls = gameState.getWalls()
        self.width = walls.width
        self.height = walls.height

        mid_x = self.width // 2
        self.home_x = (mid_x - 1) if self.red else mid_x
        self.enemy_x = mid_x if self.red else (mid_x - 1)

        self.border_crossings = [
            (self.home_x, y)
            for y in range(self.height)
            if not walls[self.home_x][y] and not walls[self.enemy_x][y]
        ]
        if not self.border_crossings:
            self.border_crossings = [
                (self.home_x, y)
                for y in range(self.height)
                if not walls[self.home_x][y]
            ]

        self.neighbors: dict[tuple[int, int], list[tuple[int, int]]] = {}
        for x in range(self.width):
            for y in range(self.height):
                if walls[x][y]:
                    continue
                nbrs = []
                for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < self.width and 0 <= ny < self.height and not walls[nx][ny]:
                        nbrs.append((nx, ny))
                self.neighbors[(x, y)] = nbrs

        self.dead_ends = self._find_dead_ends()

    def _find_dead_ends(self) -> set[tuple[int, int]]:
        """Pelt knopen met graad <= 1 iteratief af om doodlopende gangen te vinden."""
        degree = {pos: len(nbrs) for pos, nbrs in self.neighbors.items()}
        stack = [pos for pos, deg in degree.items() if deg <= 1]
        dead_ends: set[tuple[int, int]] = set()

        while stack:
            curr = stack.pop()
            if curr in dead_ends:
                continue
            dead_ends.add(curr)
            for nxt in self.neighbors[curr]:
                if nxt not in dead_ends:
                    degree[nxt] -= 1
                    if degree[nxt] <= 1:
                        stack.append(nxt)

        return dead_ends

    def is_home(self, pos: tuple[int, int]) -> bool:
        """Geeft True terug als een vakje op de eigen helft ligt."""
        mid_x = self.width // 2
        return pos[0] < mid_x if self.red else pos[0] >= mid_x

    def is_reachable(self, pos1: tuple[int, int], pos2: tuple[int, int]) -> bool:
        """Geeft True terug als er een geldig doolhofpad tussen pos1 en pos2 bestaat."""
        return self.getMazeDistance(pos1, pos2) < 10000

    def astar_action(
        self,
        gameState,
        targets: list[tuple[int, int]],
        danger_costs: dict[tuple[int, int], float] | None = None,
    ) -> str:
        """Geeft de eerste actie van het goedkoopste A*-pad naar bereikbare targets."""
        my_pos = gameState.getAgentPosition(self.index)
        reachable_targets = [t for t in targets if self.is_reachable(my_pos, t)]
        if not reachable_targets:
            return Directions.STOP
        if danger_costs is None:
            danger_costs = {}

        start_pos = my_pos
        target_set = set(reachable_targets)
        if start_pos in target_set:
            return Directions.STOP

        first_step_map: dict[tuple[int, int], str] = {}
        for action in gameState.getLegalActions(self.index):
            if action == Directions.STOP:
                continue
            nxt = gameState.generateSuccessor(self.index, action).getAgentPosition(self.index)
            first_step_map[nxt] = action

        if not first_step_map:
            return Directions.STOP

        def heuristic(pos: tuple[int, int]) -> int:
            return min(self.getMazeDistance(pos, t) for t in reachable_targets)

        pq: list[tuple[float, float, tuple[int, int], str]] = []
        best_g: dict[tuple[int, int], float] = {start_pos: 0.0}

        for nxt, action in first_step_map.items():
            g_cost = 1.0 + danger_costs.get(nxt, 0.0)
            best_g[nxt] = g_cost
            heapq.heappush(pq, (g_cost + heuristic(nxt), g_cost, nxt, action))

        while pq:
            _, g_curr, curr, first_act = heapq.heappop(pq)
            if curr in target_set:
                return first_act
            if g_curr > best_g.get(curr, float("inf")):
                continue

            for nxt in self.neighbors.get(curr, ()):
                g_next = g_curr + 1.0 + danger_costs.get(nxt, 0.0)
                if g_next < best_g.get(nxt, float("inf")):
                    best_g[nxt] = g_next
                    heapq.heappush(pq, (g_next + heuristic(nxt), g_next, nxt, first_act))

        return min(first_step_map.items(), key=lambda item: heuristic(item[0]))[1]

    def choose_offense_action(self, gameState) -> str:
        """Gedeelde aanvalslogica met toestanden CAPSULE, RETREAT en COLLECT."""
        my_pos = gameState.getAgentPosition(self.index)
        my_state = gameState.getAgentState(self.index)
        all_food = self.getFood(gameState).asList()
        food_list = [f for f in all_food if self.is_reachable(my_pos, f)]
        capsules = [c for c in self.getCapsules(gameState) if self.is_reachable(my_pos, c)]
        reachable_borders = [b for b in self.border_crossings if self.is_reachable(my_pos, b)]

        opponents = [gameState.getAgentState(i) for i in self.getOpponents(gameState)]
        scary_ghosts = [
            opp.getPosition()
            for opp in opponents
            if not opp.isPacman
            and opp.getPosition() is not None
            and opp.scaredTimer <= 2
            and self.is_reachable(my_pos, opp.getPosition())
        ]

        ghost_dist = min(
            (self.getMazeDistance(my_pos, g) for g in scary_ghosts),
            default=999,
        )

        # Strafkosten rond zichtbare spoken (afstand 0, 1 en 2)
        danger_costs: dict[tuple[int, int], float] = {}
        for g_pos in scary_ghosts:
            danger_costs[g_pos] = max(danger_costs.get(g_pos, 0.0), 1000.0)
            for nxt in self.neighbors.get(g_pos, ()):
                danger_costs[nxt] = max(danger_costs.get(nxt, 0.0), 200.0)
                for nxt2 in self.neighbors.get(nxt, ()):
                    danger_costs[nxt2] = max(danger_costs.get(nxt2, 0.0), 30.0)

        if ghost_dist <= 6:
            for cell in self.dead_ends:
                if not self.is_home(cell):
                    danger_costs[cell] = danger_costs.get(cell, 0.0) + 80.0

        # Als deze agent door muren niet bij stippen kan komen maar wel bij capsules
        # (bv. de bovenbaan van bowlingCapture), pak dan die capsules voor het team.
        if capsules and not food_list:
            nearest_capsule = min(capsules, key=lambda c: self.getMazeDistance(my_pos, c))
            return self.astar_action(gameState, [nearest_capsule], danger_costs)

        time_left = getattr(gameState.data, "timeleft", 1200)
        dist_to_border = min(
            (self.getMazeDistance(my_pos, b) for b in reachable_borders),
            default=0,
        )

        # 1. RETREAT: tijdig punten veiligstellen of vluchten bij gevaar
        should_retreat = (
            my_state.numCarrying >= 3
            or (my_state.numCarrying >= 1 and ghost_dist <= 4)
            or len(all_food) <= 2
            or (time_left < dist_to_border * 2 + 10 and my_state.numCarrying > 0)
        )
        if should_retreat and my_state.isPacman and reachable_borders:
            return self.astar_action(gameState, reachable_borders, danger_costs)

        # 2. CAPSULE: pak krachtcapsule als het spook verder weg is
        if capsules and ghost_dist < 6:
            nearest_capsule = min(
                capsules,
                key=lambda c: self.getMazeDistance(my_pos, c),
            )
            if self.getMazeDistance(my_pos, nearest_capsule) < ghost_dist:
                return self.astar_action(gameState, [nearest_capsule], danger_costs)

        # 3. COLLECT: loop naar de dichtstbijzijnde bereikbare stip
        if food_list:
            nearest_food = min(
                food_list,
                key=lambda f: self.getMazeDistance(my_pos, f),
            )
            return self.astar_action(gameState, [nearest_food], danger_costs)

        if reachable_borders:
            return self.astar_action(gameState, reachable_borders, danger_costs)
        return Directions.STOP


class VanguardOffenseAgent(VanguardBaseAgent):
    """Aanvalsagent met toestanden CAPSULE, RETREAT en COLLECT."""

    def chooseAction(self, gameState) -> str:
        """Kiest de aanvalsactie op basis van buit, gevaar en A*-paden."""
        return self.choose_offense_action(gameState)


class VanguardDefenseAgent(VanguardBaseAgent):
    """Verdedigingsagent met toestanden INTERCEPT, ALARM, ASSIST en PATROL."""

    def registerInitialState(self, gameState) -> None:
        """Slaat de eigen stippenvoorraad op en checkt of de aanvaller bij stippen kan."""
        super().registerInitialState(gameState)
        self.last_defending_food = set(self.getFoodYouAreDefending(gameState).asList())
        self.alarm_pos: tuple[int, int] | None = None

        enemy_food = self.getFood(gameState).asList()
        teammates = [i for i in self.getTeam(gameState) if i != self.index]
        self.offense_isolated = False
        if teammates and enemy_food:
            mate_start = gameState.getAgentPosition(teammates[0])
            self.offense_isolated = not any(
                self.is_reachable(mate_start, f) for f in enemy_food
            )

    def chooseAction(self, gameState) -> str:
        """Onderschept indringers, controleert alarm, helpt aanvallen of patrouilleert."""
        my_pos = gameState.getAgentPosition(self.index)
        my_state = gameState.getAgentState(self.index)
        defending_food = set(self.getFoodYouAreDefending(gameState).asList())

        missing_food = self.last_defending_food - defending_food
        if missing_food:
            reachable_missing = [p for p in missing_food if self.is_reachable(my_pos, p)]
            if reachable_missing:
                self.alarm_pos = min(
                    reachable_missing,
                    key=lambda p: self.getMazeDistance(my_pos, p),
                )
        self.last_defending_food = defending_food

        opponents = [gameState.getAgentState(i) for i in self.getOpponents(gameState)]
        invaders = [
            opp.getPosition()
            for opp in opponents
            if opp.isPacman
            and opp.getPosition() is not None
            and self.is_reachable(my_pos, opp.getPosition())
        ]

        # 1. INTERCEPT: jaag op zichtbare indringer (of houd afstand als scared)
        if invaders and (not self.offense_isolated or not my_state.isPacman):
            target_invader = min(
                invaders,
                key=lambda inv: self.getMazeDistance(my_pos, inv),
            )
            self.alarm_pos = None

            if my_state.scaredTimer > 0:
                legal_actions = gameState.getLegalActions(self.index)
                best_act = Directions.STOP
                best_score = -9999.0
                fallback_act = Directions.STOP
                max_safe_dist = -1

                for action in legal_actions:
                    if action == Directions.STOP:
                        continue
                    nxt = gameState.generateSuccessor(self.index, action).getAgentPosition(
                        self.index
                    )
                    if not self.is_home(nxt):
                        continue
                    dist = self.getMazeDistance(nxt, target_invader)
                    if dist > max_safe_dist:
                        max_safe_dist = dist
                        fallback_act = action
                    if dist >= 2:
                        score = -abs(dist - 2.5)
                        if score > best_score:
                            best_score = score
                            best_act = action

                return best_act if best_act != Directions.STOP else fallback_act

            return self.astar_action(gameState, [target_invader])

        # Op gescheiden kaarten (bv. bowlingCapture) kan de vaste aanvaller geen stippen
        # bereiken en neemt de verdediger de aanval over zodra de eigen helft veilig is.
        if self.offense_isolated:
            return self.choose_offense_action(gameState)

        # 2. ALARM: onderzoek laatst verdwenen stip buiten zichtbereik
        if self.alarm_pos is not None:
            if self.getMazeDistance(my_pos, self.alarm_pos) <= 1:
                self.alarm_pos = None
            else:
                return self.astar_action(gameState, [self.alarm_pos])

        # 3. PATROL: bewaak de middelste bereikbare grensovergang
        reachable_borders = [b for b in self.border_crossings if self.is_reachable(my_pos, b)]
        if reachable_borders:
            central_border = reachable_borders[len(reachable_borders) // 2]
            return self.astar_action(gameState, [central_border])
        return Directions.STOP
