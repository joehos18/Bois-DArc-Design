# Our Cozy Shop workbench (Bois D'Arc Design): make the cozy package importable inside FreeCAD (client + the document object proxies).
import os
import sys

COZY = os.environ.get("COZY_HOME", r"/path/to/workspace\Claude\cozycad")
if os.path.isdir(COZY) and COZY not in sys.path:
    sys.path.append(COZY)
