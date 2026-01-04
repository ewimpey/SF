map saver

{
  "w": 10,
  "h": 8,
  "tiles": [
    ["P","P","P","P","P","P","P","P","P","P"],
    ["P","P","F","F","P","P","P","W","W","P"],
    ["P","P","F","F","P","P","P","W","W","P"],
    ["P","P","P","P","P","S","S","S","P","P"],
    ["P","P","P","P","P","S","D","S","P","P"],
    ["P","P","P","P","P","S","S","S","P","P"],
    ["P","P","P","P","P","P","P","P","P","P"],
    ["P","P","P","P","P","P","P","P","P","P"]
  ],
    "decor": [
    { "key": "wall_chunk", "x": 7, "y": 1, "w": 2, "h": 2, "layer": "ground" }
  ],
  "spawns": {
    "blue": [{"x":1,"y":1},{"x":1,"y":3},{"x":2,"y":2},{"x":1,"y":5}],
    "red":  [{"x":9,"y":1},{"x":8,"y":3},{"x":6,"y":2},{"x":8,"y":5}, {"x":8,"y":7}]
  },
  "placements": [
  {"unit": "Will", "team": "blue", "x": 1, "y": 1},
  {"unit": "Green Gool",  "team": "red",  "x": 9, "y": 1},
  {"unit": "Cheese Rat",  "team": "red",  "x": 8, "y": 3},
  {"unit": "Cheese Rat",  "team": "red",  "x": 6, "y": 2},
  {"unit": "Slime",  "team": "red",  "x": 8, "y": 5},
  {"unit": "Slime",  "team": "red",  "x": 9, "y": 4},
  {"unit": "Slime",  "team": "red",  "x": 8, "y": 7}
]

}
