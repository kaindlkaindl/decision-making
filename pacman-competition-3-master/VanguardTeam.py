# VanguardTeam.py
# ---------------
# Team Vanguard voor Pacman Capture The Flag (DM-E).
#
# Architectuur:
# Beide agents gebruiken een deterministische Finite State Machine (FSM) met
# vooraf berekende doolhofafstanden (getMazeDistance).
#
# Rolverdeling:
# - VanguardOffenseAgent: verzamelt pellets aan de overkant en keert op tijd
#   terug naar de eigen helft om punten veilig te stellen.
# - VanguardDefenseAgent: bewaakt de eigen helft via direct zicht, een
#   voedsel-alarm bij verdwijnende stippen en grenspatrouille.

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
    """Stel het team samen met een vaste aanvaller en een vaste verdediger."""
    return [globals()[first](firstIndex), globals()[second](secondIndex)]


class VanguardBaseAgent(CaptureAgent):
    """Basis-agent met gedeelde hulpfuncties voor grensdetectie en navigatie."""

    def registerInitialState(self, gameState) -> None:
        """Initialiseer borddimensies, grenslijnen en open grensovergangen."""
        super().registerInitialState(gameState)
        self.start = gameState.getAgentPosition(self.index)
        walls = gameState.getWalls()
        self.width = walls.width
        self.height = walls.height

        # Rood speelt links (x < mid_x), blauw speelt rechts (x >= mid_x).
        mid_x = self.width // 2
        self.home_x = (mid_x - 1) if self.red else mid_x
        self.enemy_x = mid_x if self.red else (mid_x - 1)

        # Verzamel alle open doorgangen op de middenlijn.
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

    def is_home(self, pos: tuple[int, int]) -> bool:
        """Geef True terug als een positie op de eigen helft van het bord ligt."""
        mid_x = self.width // 2
        return pos[0] < mid_x if self.red else pos[0] >= mid_x

    def get_best_action_towards(
        self,
        gameState,
        target_pos: tuple[int, int],
        avoid_positions: set[tuple[int, int]] | None = None,
    ) -> str:
        """Kies de legale zet die de doolhofafstand tot target_pos minimaliseert."""
        if avoid_positions is None:
            avoid_positions = set()

        legal_actions = gameState.getLegalActions(self.index)
        moving_actions = [a for a in legal_actions if a != Directions.STOP]
        if not moving_actions:
            return Directions.STOP

        best_action = None
        min_dist = 999999

        for action in moving_actions:
            succ = gameState.generateSuccessor(self.index, action)
            next_pos = succ.getAgentPosition(self.index)
            if next_pos in avoid_positions:
                continue

            dist = self.getMazeDistance(next_pos, target_pos)
            if dist < min_dist:
                min_dist = dist
                best_action = action

        # Valt terug op de dichtstbijzijnde zet als alle zetten geblokkeerd zijn.
        if best_action is None:
            best_action = min(
                moving_actions,
                key=lambda a: self.getMazeDistance(
                    gameState.generateSuccessor(self.index, a).getAgentPosition(self.index),
                    target_pos,
                ),
            )

        return best_action


class VanguardOffenseAgent(VanguardBaseAgent):
    """Aanvalsagent met 3 toestanden: RETREAT, CAPSULE en COLLECT."""

    def chooseAction(self, gameState) -> str:
        """Bepaal de volgende aanvalsactie op basis van de FSM-prioriteiten."""
        my_pos = gameState.getAgentPosition(self.index)
        my_state = gameState.getAgentState(self.index)
        food_list = self.getFood(gameState).asList()
        capsules = self.getCapsules(gameState)

        opponents = [gameState.getAgentState(i) for i in self.getOpponents(gameState)]
        scary_ghosts = [
            opp.getPosition()
            for opp in opponents
            if not opp.isPacman
            and opp.getPosition() is not None
            and opp.scaredTimer <= 2
        ]

        ghost_dist = min(
            (self.getMazeDistance(my_pos, g) for g in scary_ghosts),
            default=999,
        )

        # Markeer posities van gevaarlijke spoken en hun directe buren als verboden.
        forbidden_cells: set[tuple[int, int]] = set()
        for g_pos in scary_ghosts:
            forbidden_cells.add(g_pos)
            for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
                forbidden_cells.add((g_pos[0] + dx, g_pos[1] + dy))

        # TOESTAND 1: RETREAT (terugkeren naar eigen helft om punten te verzilveren)
        time_left = getattr(gameState.data, "timeleft", 1200)
        dist_to_border = min(
            self.getMazeDistance(my_pos, b) for b in self.border_crossings
        )

        should_retreat = (
            my_state.numCarrying >= 3
            or (my_state.numCarrying >= 1 and ghost_dist <= 4)
            or len(food_list) <= 2
            or (time_left < dist_to_border * 2 + 10 and my_state.numCarrying > 0)
        )

        if should_retreat and my_state.isPacman:
            nearest_border = min(
                self.border_crossings,
                key=lambda b: self.getMazeDistance(my_pos, b),
            )
            return self.get_best_action_towards(gameState, nearest_border, forbidden_cells)

        # TOESTAND 2: CAPSULE (pak krachtcapsule als spook dichtbij is)
        if capsules and ghost_dist < 6:
            nearest_capsule = min(
                capsules,
                key=lambda c: self.getMazeDistance(my_pos, c),
            )
            if self.getMazeDistance(my_pos, nearest_capsule) < ghost_dist:
                return self.get_best_action_towards(gameState, nearest_capsule, forbidden_cells)

        # TOESTAND 3: COLLECT (loop naar de dichtstbijzijnde stip)
        if food_list:
            nearest_food = min(
                food_list,
                key=lambda f: self.getMazeDistance(my_pos, f),
            )
            return self.get_best_action_towards(gameState, nearest_food, forbidden_cells)

        nearest_border = min(
            self.border_crossings,
            key=lambda b: self.getMazeDistance(my_pos, b),
        )
        return self.get_best_action_towards(gameState, nearest_border)


class VanguardDefenseAgent(VanguardBaseAgent):
    """Verdedigingsagent met 3 toestanden: INTERCEPT, ALARM en PATROL."""

    def registerInitialState(self, gameState) -> None:
        """Sla de beginvoorraad verdedigde stippen op voor het inbreker-alarm."""
        super().registerInitialState(gameState)
        self.last_defending_food = set(self.getFoodYouAreDefending(gameState).asList())
        self.alarm_pos: tuple[int, int] | None = None

    def chooseAction(self, gameState) -> str:
        """Bepaal de volgende verdedigingsactie op basis van zicht en voedsel-alarm."""
        my_pos = gameState.getAgentPosition(self.index)
        my_state = gameState.getAgentState(self.index)
        defending_food = set(self.getFoodYouAreDefending(gameState).asList())

        missing_food = self.last_defending_food - defending_food
        if missing_food:
            self.alarm_pos = min(
                missing_food,
                key=lambda p: self.getMazeDistance(my_pos, p),
            )
        self.last_defending_food = defending_food

        opponents = [gameState.getAgentState(i) for i in self.getOpponents(gameState)]
        invaders = [
            opp.getPosition()
            for opp in opponents
            if opp.isPacman and opp.getPosition() is not None
        ]

        # TOESTAND 1: INTERCEPT (indringer zichtbaar -> jagen of op afstand blokkeren)
        if invaders:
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

            return self.get_best_action_towards(gameState, target_invader)

        # TOESTAND 2: ALARM (eigen stip verdwenen in fog-of-war -> onderzoek locatie)
        if self.alarm_pos is not None:
            if self.getMazeDistance(my_pos, self.alarm_pos) <= 1:
                self.alarm_pos = None
            else:
                return self.get_best_action_towards(gameState, self.alarm_pos)

        # TOESTAND 3: PATROL (bewaak de middelste grensovergang)
        central_border = self.border_crossings[len(self.border_crossings) // 2]
        return self.get_best_action_towards(gameState, central_border)
