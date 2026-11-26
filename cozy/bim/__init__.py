"""Bois D'Arc Design BIM (10-20, Joe: "You might want to go get a BIM tool and incorporate that into CC") - Joe is building his OWN house.

Our own code and names, on open tools whose licences keep Bois D'Arc Design publishable: FreeCAD 1.1 (LGPL, Part + TechDraw geometry, run
headless like the rest of the engine) and IfcOpenShell (LGPL, IFC4 read / write). Bonsai (BlenderBIM, GPL) was studied for what a
woodworker needs from BIM, never copied.

  model.py      the building: levels, layered walls (siding + sheathing + studs + drywall), floors, roofs (gable / hip / shed),
                stairs to code, door + window openings, rooms with areas - one JSON recipe, inches, Z up
  geometry.py   every element as prisms (an outline in a plane pushed along that plane's normal) - the ONE shape the window, the
                views and IFC all read
  framing.py    the wood part: studs at 16 / 24 o.c., double top plates, king / jack studs, headers by span, cripples, sills,
                corners, T-intersections, blocking (built-in backing too) -> members
  lumber.py     the framing lumber list: 2x4 / 2x6 by stock length, counts, board feet, priced (cozy quote)
  builtins.py   Cabinet Maker cabinets, the vanity, the hutch and routed doors placed in a room against the real wall lengths and
                openings, with the clearance checks
  schedules.py  door / window / room / material schedules -> CSV + PDF
  ifc.py        IFC4 save + open (exchange with architects and builders), round trip proven
  views.py      plan, elevation and section of a level (SVG / PDF / PNG + line JSON for the shop drawings)"""
