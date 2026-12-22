------------------------------ MODULE Breaker ------------------------------
(* The shared circuit breaker, as in gateway/lua/breaker_acquire.lua and breaker_report.lua.
   After a line has closed, exactly one request at a time may test it, however many gateway
   copies there are, and a copy that dies during its test must not block the line for ever. *)
EXTENDS Integers, FiniteSets

CONSTANT Copies
VARIABLES breaker, \* closed, open or half_open
          probe,   \* the copy that may test now, or "nobody"
          doing    \* what each copy is doing: idle, asking, probing or dead

vars == <<breaker, probe, doing>>

Init == breaker = "closed" /\ probe = "nobody" /\ doing = [c \in Copies |-> "idle"]

Ask(c) == /\ doing[c] = "idle" /\ breaker = "closed"
          /\ doing' = [doing EXCEPT ![c] = "asking"] /\ UNCHANGED <<breaker, probe>>

Probe(c) == /\ doing[c] = "idle" /\ breaker = "half_open" /\ probe = "nobody"
            /\ probe' = c /\ doing' = [doing EXCEPT ![c] = "probing"] /\ UNCHANGED breaker

\* An ordinary call can end after the line has closed. It must not open the line again.
AskEnds(c) == /\ doing[c] = "asking"
              /\ doing' = [doing EXCEPT ![c] = "idle"]
              /\ \/ UNCHANGED <<breaker, probe>>
                 \/ breaker = "closed" /\ breaker' = "open" /\ UNCHANGED probe

ProbeEnds(c) == /\ doing[c] = "probing"
                /\ doing' = [doing EXCEPT ![c] = "idle"]
                /\ IF probe = c
                   THEN probe' = "nobody" /\ breaker' \in {"closed", "open"}
                   ELSE UNCHANGED <<breaker, probe>>

Wait == breaker = "open" /\ breaker' = "half_open" /\ UNCHANGED <<probe, doing>>

Die(c) == doing[c] \in {"asking", "probing"} /\ doing' = [doing EXCEPT ![c] = "dead"] /\ UNCHANGED <<breaker, probe>>

\* The permission to test runs out after the longest time a call may take, so its owner has finished or died.
PermissionEnds == /\ probe # "nobody" /\ doing[probe] # "probing"
                  /\ probe' = "nobody" /\ UNCHANGED <<breaker, doing>>

Next == Wait \/ PermissionEnds \/ \E c \in Copies : Ask(c) \/ Probe(c) \/ AskEnds(c) \/ ProbeEnds(c) \/ Die(c)
Spec == Init /\ [][Next]_vars /\ WF_vars(Wait) /\ WF_vars(PermissionEnds) /\ \A c \in Copies : WF_vars(ProbeEnds(c))

OneTestAtATime == Cardinality({c \in Copies : doing[c] = "probing"}) <= 1
NoTestWhileClosed == \A c \in Copies : doing[c] = "probing" => breaker = "half_open"
\* The line never stays shut while nobody may test it.
AlwaysTestable == [](probe # "nobody" => <>(probe = "nobody"))
=============================================================================
