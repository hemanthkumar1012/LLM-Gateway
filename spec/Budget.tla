------------------------------- MODULE Budget -------------------------------
(* How the gateway keeps a team inside its budget, as in gateway/lua/open.lua and close.lua.

   A request first holds its highest possible cost. When the answer is there, the hold is replaced
   by the real cost. A gateway can crash at any moment, so holds expire. An expiry can also hit a
   request that is only slow, because nobody can tell "slow" from "dead" from the outside.

   TLC tries every order of these steps. *)
EXTENDS Integers, FiniteSets

CONSTANTS Requests, Budget, Most, \* Most: the highest possible cost of one request
          ChargeExpired           \* what happens to an expired hold: TRUE = charged in full, FALSE = given back

VARIABLES spent,   \* what Redis has counted
          held,    \* the requests with a hold
          state,   \* idle, held, billed, done, refused or dead
          bill     \* what the provider will really charge

vars == <<spent, held, state, bill>>

RECURSIVE Sum(_)
Sum(S) == IF S = {} THEN 0 ELSE LET r == CHOOSE x \in S : TRUE IN bill[r] + Sum(S \ {r})

Billed == {r \in Requests : bill[r] > 0}

Init == /\ spent = 0 /\ held = {}
        /\ state = [r \in Requests |-> "idle"]
        /\ bill = [r \in Requests |-> 0]

Open(r) == /\ state[r] = "idle"
           /\ IF spent + Cardinality(held) * Most + Most <= Budget
              THEN held' = held \cup {r} /\ state' = [state EXCEPT ![r] = "held"]
              ELSE held' = held /\ state' = [state EXCEPT ![r] = "refused"]
           /\ UNCHANGED <<spent, bill>>

\* The provider has done the work and will send a bill, whatever happens to us now.
Answer(r) == /\ state[r] = "held"
             /\ \E cost \in 1..Most : bill' = [bill EXCEPT ![r] = cost]
             /\ state' = [state EXCEPT ![r] = "billed"]
             /\ UNCHANGED <<spent, held>>

Close(r) == /\ state[r] = "billed"
            /\ state' = [state EXCEPT ![r] = "done"]
            /\ held' = held \ {r}
            \* If the expired hold was already charged in full, the real cost must not be added on top.
            /\ spent' = IF r \in held \/ ~ChargeExpired THEN spent + bill[r] ELSE spent
            /\ UNCHANGED bill

Crash(r) == /\ state[r] \in {"held", "billed"}
            /\ state' = [state EXCEPT ![r] = "dead"]
            /\ UNCHANGED <<spent, held, bill>>

Expire(r) == /\ r \in held
             /\ held' = held \ {r}
             /\ spent' = IF ChargeExpired THEN spent + Most ELSE spent
             /\ UNCHANGED <<state, bill>>

Next == \E r \in Requests : Open(r) \/ Answer(r) \/ Close(r) \/ Crash(r) \/ Expire(r)

Spec == Init /\ [][Next]_vars /\ WF_vars(\E r \in Requests : Expire(r))

\* The promise: what the providers bill never crosses the budget.
NeverOverBudget == Sum(Billed) <= Budget
\* What Redis has counted, together with what is held, never crosses it either.
CountStaysInside == spent + Cardinality(held) * Most <= Budget
\* No money stays locked for ever.
HoldsEnd == <>[](\A r \in Requests : state[r] = "idle" \/ r \notin held)
=============================================================================
