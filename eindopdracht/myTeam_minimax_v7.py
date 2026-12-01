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

"""ApexPredators V7: depth-limited team minimax with alpha-beta pruning.
For the UC Berkeley Pacman Capture the Flag framework (ai.berkeley.edu).
Independent implementation for educational use; keep the framework license.
"""
import time
import os
from math import inf
from captureAgents import CaptureAgent
from game import Configuration, Directions
from collections import deque

SEARCH_SECONDS = float(os.environ.get("MINIMAX_SECONDS", "0.20"))  # The supplied engine warns at 1 s per move.
MAX_DEPTH = 12

HISTORY_LENGTH = 12
HISTORY_PENALTY = 2.0
STOP_PENALTY = 3.0
REVERSE_PENALTY = 1.5

DEFENSE_FOOD_WEIGHT = 8.0
DEFENSE_DISTANCE_SCALE = 4.0
INVADER_FOOD_THREAT = 10.0
TRAP_WEIGHT = 16.0
CAPSULE_PROGRESS = 2.5
CAPSULE_REWARD = 30.0

def createTeam(firstIndex, secondIndex, isRed,
               first='MinimaxAgent', second='MinimaxAgent', **kwargs):
    memory = {}
    return [MinimaxAgent(firstIndex, memory),
            MinimaxAgent(secondIndex, memory)]


class SearchTimeout(Exception):
    pass


class MinimaxAgent(CaptureAgent):
    def __init__(self, index, memory=None):
        self.history = deque(maxlen=HISTORY_LENGTH)
        super().__init__(index)
        self.memory = memory if memory is not None else {}

    def registerInitialState(self, gameState):
        super().registerInitialState(gameState)
        self.team = set(self.getTeam(gameState))
        self.opponents = set(self.getOpponents(gameState))
        self.n = gameState.getNumAgents()
        walls = gameState.getWalls()
        self.mid = walls.width // 2
        self.cells = [(x, y) for x in range(walls.width)
                      for y in range(walls.height) if not walls[x][y]]
        self.home = {i: [p for p in self.cells
                        if p[0] == (self.mid - 1 if gameState.isOnRedTeam(i)
                                    else self.mid)
                        and not walls[self.mid if gameState.isOnRedTeam(i)
                                      else self.mid - 1][p[1]]]
                     for i in range(self.n)}
        # Precompute return distances outside the per-turn search budget.
        self.home_dist = {}
        self.history.clear()
        for i in range(self.n):
            gates = self.home[i]
            self.home_dist[i] = {p: min((self.getMazeDistance(p, g)
                                         for g in gates), default=0)
                                 for p in self.cells}
        for i in self.opponents:
            self.memory[i] = gameState.getInitialAgentPosition(i)
        self.completed_depth = 0
        self.nodes = 0
        self.distances = self.distancer._distances
        self.food_cache = {}
        cells = set(self.cells)
        nbr = {p: [(p[0]+dx,p[1]+dy) for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)) if (p[0]+dx,p[1]+dy) in cells] for p in cells}
        alive = set(cells)
        degree = {p: len(ns) for p,ns in nbr.items()}
        queue = deque(p for p in cells if degree[p] <= 1)
        parent = {}
        while queue:
            p = queue.popleft()
            if p not in alive:
                continue
            alive.remove(p)
            for q in nbr[p]:
                if q in alive:
                    parent[p] = q
                    degree[q] -= 1
                    if degree[q] == 1:
                        queue.append(q)
        self.traps = {}
        for p in parent:
            q, depth = p, 0
            while q in parent:
                q = parent[q]
                depth += 1
            if q in alive:
                self.traps[p] = (q, depth)
        self.capsule_cache = {}
        self.teams_sorted = (tuple(sorted(self.team)), tuple(sorted(self.opponents)))

    @staticmethod
    def grid(p):
        return (int(p[0] + 0.5), int(p[1] + 0.5))

    def distance(self, a, b):
        return self.distances.get((a, b), 999)

    def check_time(self):
        if time.perf_counter() >= self.deadline:
            raise SearchTimeout

    def estimated_state(self, observed):
        """Build one plausible complete state without modifying the observation."""
        state = observed.deepCopy()
        teammates = [observed.getAgentPosition(i) for i in self.team]
        for i in self.opponents:
            self.check_time()
            pos = observed.getAgentPosition(i)
            if pos is not None:
                self.memory[i] = pos
                continue
            agent = state.getAgentState(i)
            last = self.memory.get(i) or observed.getInitialAgentPosition(i)
            red = observed.isOnRedTeam(i)
            # Red Pacman is on the right, blue Pacman on the left.
            candidates = [p for p in self.cells
                          if ((p[0] >= self.mid) == red) == agent.isPacman]
            hidden = [p for p in candidates if all(
                q is None or abs(p[0]-q[0]) + abs(p[1]-q[1]) > 5
                for q in teammates)]
            pool = hidden or candidates
            if not pool:
                raise ValueError('No plausible position for hidden agent')
            noisy = observed.getAgentDistances()
            me = observed.getAgentPosition(self.index)
            if noisy is not None and len(noisy) > i:
                compatible = [p for p in pool if observed.getDistanceProb(
                    abs(p[0]-me[0])+abs(p[1]-me[1]), noisy[i]) > 0]
                pool = compatible or pool
            pos = min(pool, key=lambda p: self.distance(p, last))
            agent.configuration = Configuration(pos, Directions.STOP)
        return state

    def evaluate(self, state):
        """Shared utility: score, progress, risk and complementary tasks."""
        score = 100.0 * self.getScore(state)
        if state.isOver() or state.data.timeleft <= 0:
            return score + (10000 if score > 0 else -10000 if score < 0 else 0)
        agents = [state.getAgentState(i) for i in range(self.n)]
        positions = [a.getPosition() for a in agents]
        # Successor states share immutable food data until food changes.
        # Keep a reference in the cache so an object id cannot be reused.
        data = state.data.food.data
        key = id(data)
        entry = self.food_cache.get(key)
        if entry is None:
            red_food, blue_food = [], []
            for x, column in enumerate(data):
                target = red_food if x < self.mid else blue_food
                target.extend((x, y) for y, present in enumerate(column) if present)
            our_food, their_food = (red_food, blue_food) if self.red else (blue_food, red_food)
            entry = (data, our_food, their_food, {})
            self.food_cache[key] = entry
        _, our_food, their_food, nearest = entry
        score += 12.0 * (len(our_food) - len(their_food))
        our_caps = tuple(self.getCapsulesYouAreDefending(state))
        their_caps = tuple(self.getCapsules(state))
        score += CAPSULE_REWARD * (len(our_caps) - len(their_caps))
        distance = self.distance

        def team_value(team, rivals, food, capsules):
            value = 0.0
            attack, defense = {}, {}
            food_choices = {}
            invaders = [j for j in rivals if agents[j].isPacman]
            for i in team:
                a, p = agents[i], positions[i]
                carrying = a.numCarrying
                home = self.home_dist[i].get(p, 0)
                value += carrying * (25.0 - min(15.0, 0.5 * home))
                # More food in hand makes homeward progress more valuable.
                value -= 2.0 * home * carrying / (carrying + 2.0)
                if carrying and state.data.timeleft < 4 * (home + 4):
                    value -= 20.0 * carrying
                cache_key = (i in self.team, p)
                choices = nearest.get(cache_key)
                if choices is None:
                    choices = sorted((distance(p, f), f) for f in food)[:2]
                    nearest[cache_key] = choices
                food_choices[i] = choices
                # Bounded progress: avoid an abrupt reward jump at the border.
                attack[i] = -3.0 * (choices[0][0] if choices else 0)
                power = min(agents[j].scaredTimer for j in rivals)
                if capsules and power < 8:
                    ck = (p, capsules)
                    dc = self.capsule_cache.get(ck)
                    if dc is None:
                        dc = min(distance(p, c) for c in capsules)
                        self.capsule_cache[ck] = dc
                    attack[i] += CAPSULE_PROGRESS * max(0, 12-dc) * (1-power/8)
                if a.isPacman:
                    active = [j for j in rivals if not agents[j].isPacman
                              and agents[j].scaredTimer <= 1]
                    danger = min((distance(p, positions[j]) for j in active), default=99)
                    value -= 9.0 * max(0, 4-danger)
                    # Estimate whether a ghost can reach the dead-end exit first.
                    trap = self.traps.get(p)
                    if trap is not None:
                        gate, depth = trap
                        if (gate[0] >= self.mid) == state.isOnRedTeam(i):
                            arrival = min((max(distance(positions[j], gate), agents[j].scaredTimer)
                                           for j in rivals if not agents[j].isPacman), default=999)
                            margin = max(0, depth + 2 - arrival)
                            if margin and capsules:
                                for c in capsules:
                                    dc = distance(p, c)
                                    if self.traps.get(c, (None, 0))[0] == gate and dc < danger and dc < arrival:
                                        margin *= 0.25
                                        break
                            value -= TRAP_WEIGHT * min(6, margin) * (1 + 0.12*carrying)
                    value += 0.8 * min(power, 20)
                    # Eating a scared ghost does not score directly; prefer food.
                    value += max((1.5 * max(0, 5-distance(p, positions[j]))
                                  for j in rivals if not agents[j].isPacman
                                  and distance(p, positions[j])+1 < agents[j].scaredTimer), default=0.0)
                defense[i] = {}
                for j in invaders:
                    q = positions[j]
                    d = distance(p, q)
                    # Favor meeting an invader at a reachable exit over following it.
                    exit_cost = min((distance(p, g) +
                        3.0 * max(0, distance(p, g)-distance(q, g)) +
                        0.5 * distance(q, g) for g in self.home[i]), default=d)
                    cost = min(d, exit_cost)
                    # Prioritize loaded invaders, but discount difficult interceptions.
                    carried = agents[j].numCarrying
                    priority = (DEFENSE_FOOD_WEIGHT * carried /
                                (1.0 + cost / DEFENSE_DISTANCE_SCALE))
                    if a.scaredTimer > 0:
                        priority = 0.0
                    defense[i][j] = (-3.0 * min(cost, 20) + priority
                                     - (10.0 if a.isPacman else 0.0)
                                     - 2.0 * min(a.scaredTimer, 10))
            i, k = team
            # Distinct food targets if both attack; one pursuer per invader.
            pairs = [(-3.0 * (d+e) + attack[i] + attack[k]
                      + 3.0 * (food_choices[i][0][0] + food_choices[k][0][0]))
                     for d,f in food_choices[i]
                     for e,g in food_choices[k] if f != g]
            both_attack = max(pairs, default=attack[i]+attack[k])
            # Allocate at least one attacker when there is a single invader.
            # Defense contributes a bounded cost; the same invader is never
            # counted twice. Normalize by the assigned defender's attack cost
            # to avoid a sudden benefit just from a rival crossing the border.
            if invaders:
                assignments = [attack[k] + defense[i][j] for j in invaders]
                assignments += [attack[i] + defense[k][j] for j in invaders]
                if len(invaders) > 1:
                    assignments += [defense[i][j]+defense[k][l] for j in invaders for l in invaders if j != l]
                # Balance interception rewards: an invader holding our food
                # must never become desirable just because it is a valuable target.
                threat = INVADER_FOOD_THREAT * sum(agents[j].numCarrying for j in invaders)
                value += max(assignments) - 35.0 * len(invaders) - threat
            else:
                value += both_attack
            value -= 3.0 * max(0, 6-distance(positions[i], positions[k]))
            value += 8.0 * sum(agents[i].isPacman for i in team)
            return value

        return score + team_value(*self.teams_sorted, their_food, their_caps) \
                     - team_value(*self.teams_sorted[::-1], our_food, our_caps)

    def successors(self, state, agent, preferred=None, order=True):
        """Order children by the static evaluation; never discard legal moves."""
        children = []
        for action in state.getLegalActions(agent):
            self.check_time()
            child = state.generateSuccessor(agent, action)
            value = self.evaluate(child) if order else 0.0
            children.append((action, child, value))
        maximizing = agent in self.team
        children.sort(key=lambda c: (c[0] == preferred,
                                     c[2] if maximizing else -c[2]), reverse=True)
        return children

    def minimax(self, state, depth, agent, alpha, beta):
        self.check_time()
        self.nodes += 1
        if depth == 0 or state.isOver() or state.data.timeleft <= 0:
            return self.evaluate(state)
        children = self.successors(state, agent, order=depth > 2)
        if not children:
            return self.evaluate(state)
        next_agent = (agent + 1) % self.n
        if agent in self.team:
            value = -inf
            for _, child, _ in children:
                value = max(value, self.minimax(child, depth-1, next_agent, alpha, beta))
                alpha = max(alpha, value)
                if alpha >= beta:
                    break
            return value
        value = inf
        for _, child, _ in children:
            value = min(value, self.minimax(child, depth-1, next_agent, alpha, beta))
            beta = min(beta, value)
            if alpha >= beta:
                break
        return value

    def search_root(self, state, depth, preferred):

        best_value, best_action = -inf, preferred
        alpha, beta = -inf, inf

        next_agent = (self.index + 1) % self.n

        current_direction = (
            state.getAgentState(self.index)
            .configuration.direction
        )

        reverse = Directions.REVERSE[current_direction]

        for action, child, static in self.successors(
            state, self.index, preferred
        ):

            next_pos = self.grid(
                child.getAgentPosition(self.index)
            )

            penalty = 0.0

            # Straf voor stilstaan
            if action == Directions.STOP:
                penalty += STOP_PENALTY

            # Straf voor omdraaien
            elif action == reverse:
                penalty += REVERSE_PENALTY

            # Straf voor herhaaldelijk bezochte posities
            penalty += (
                HISTORY_PENALTY * self.history.count(next_pos)
            )

            # Minimax met gecorrigeerde alpha-beta grenzen
            value = static - penalty if depth == 1 else self.minimax(
                child,
                depth - 1,
                next_agent,
                alpha + penalty,
                beta + penalty
            ) - penalty

            if value > best_value:
                best_value = value
                best_action = action

            alpha = max(alpha, best_value)

        return best_action

    def chooseAction(self, gameState):

        self.deadline = time.perf_counter() + SEARCH_SECONDS
        self.food_cache = {}
        self.capsule_cache = {}
        legal = gameState.getLegalActions(self.index)

        if not legal:
            return Directions.STOP

        # Huidige positie opslaan
        pos = self.grid(
            gameState.getAgentPosition(self.index)
        )

        self.history.append(pos)

        best = next(
            (a for a in legal if a != Directions.STOP),
            legal[0]
        )

        self.nodes = 0
        self.completed_depth = 0

        try:
            state = self.estimated_state(gameState)

            for depth in range(1, MAX_DEPTH + 1):

                candidate = self.search_root(
                    state, depth, best
                )

                if candidate in legal:
                    best = candidate
                    self.completed_depth = depth

        except SearchTimeout:
            pass

        # Debug informatie
        if os.environ.get("MINIMAX_DEBUG"):
            print(
            f"Agent: {self.index} | "
            f"Depth: {self.completed_depth} | "
            f"Nodes: {self.nodes} | "
            f"Action: {best}"
        )

        return best


# Optional aliases for configurations using the previous agent class names.
OffensiveAgent = MinimaxAgent
DefensiveAgent = MinimaxAgent
