# Friendslop example map (example-1)
 
25x25, point-symmetric: (x,y) maps to (24-x, 24-y). Team A base at (0,0), team B base at (24,24). Coordinates are (x,y), x to the right, y down. Made for design v0.4 and checked with a script (see Checks).
 
## Map (terrain plus items)
 
```
    0123456789012345678901234
 0  A......:.....:..~........
 1  ......f:f.R..:..~...p....
 2  ...r..f:f....:..~.*......
 3  .......:.....:..~........
 4  ..ffff..:::::.ff~~#######
 5  ..ffff*.......ff..#......
 6  ..ffff...fff......#..R...
 7  ::::.....fff..#...#...b..
 8  ....:...#fff......#f*....
 9  .R.h:h...#.hh.....#ff....
10  ...h:h...*.hh*....#######
11  ....:.....*..hhhhh.......
12  ::::...hhhhhRhhhhh...::::
13  .......hhhhh..*.....:....
14  #######....*hh.*...h:h...
15  ....ff#.....hh.#...h:h.R.
16  ....*f#......fff#...:....
17  ..b...#...#..fff.....::::
18  ...R..#......fff...ffff..
19  ......#..ff.......*ffff..
20  #######~~ff.:::::..ffff..
21  ........~..:.....:.......
22  ......*.~..:....f:f..r...
23  ....p...~..:..R.f:f......
24  ........~..:.....:......B
```
 
Legend:
 
| Symbol | Meaning |
|---|---|
| `.` | plains (move cost 1) |
| `f`, `h` | forest, hills (cost 2) |
| `~` | river (needs rope) |
| `#` | rock wall (needs pickaxe) |
| `:` | chasm (needs bridge kit) |
| `A`, `B` | bases |
| `r`, `p`, `b` | rope, pickaxe, bridge kit |
| `R` | relic (weight 3) |
| `*` | other item |
 
## Team A's half (B is the mirror image)
 
| Item | Tile | Behind |
|---|---|---|
| Rope (w1) | (3,2) | nothing, near base |
| Satchel (+AP cap) | (6,5) | nothing |
| Vision lens | (9,10) | nothing, exposed toward the centre |
| Pickaxe (w2), boots | (20,1), (18,2) | river pocket in the top-right (needs rope) |
| Bridge kit (w2), toolkit, **relic** | (2,17), (4,16), (3,18) | rock-wall pocket in the bottom-left (needs pickaxe) |
| **Relic** | (10,1) | chasm pocket at the top (needs bridge kit) |
| **Relic** | (1,9) | chasm pocket on the left edge (needs bridge kit) |
 
Key chain: rope, then pickaxe, then bridge kit, then the relics.
 
Centre: the 7th relic at (12,12) on hills. Contested items: satchel at (10,11) and (14,13), lens at (11,14) and (13,10).
 
## Checks (Dijkstra with 8-direction movement and the no-corner-squeeze rule)
- With no keys, the centre and the enemy base are reachable. A to centre costs 16 AP, A to B base costs 31 AP.
- The pickaxe is unreachable without rope, and the bridge kit is unreachable without the pickaxe.
- All 6 gated relics are reachable once all three keys are held.
- Item costs from A with all keys: own relics 9 to 18 AP, enemy relics 21 to 23 AP, centre relic 15 AP.
 
