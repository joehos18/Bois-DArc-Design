# Our Cozy Shop workbench (Bois D'Arc Design). The screen is a THIN CLIENT: every command goes to the Cozy engine service (its own process,
# headless FreeCAD), so a long job can never freeze FreeCAD (Fusion lesson 3c-5). M2 (10-17-2026): the Fusion-style workspace -
# tabs Solid | Relief | Joinery | CAM | Verify, the browser tree, the timeline, the CAM workspace, the pie menu, the dark Cozy look.


class OurCozyShopWorkbench(Workbench):  # noqa: F821  (FreeCAD provides Workbench in InitGui)
    MenuText = "Our Cozy Shop"
    ToolTip = "Bois D'Arc Design - Our Cozy Shop"
    Icon = ""
    TABS = {
        "Solid": ["Cozy_NewDoor", "Cozy_Parameters", "Cozy_Browser", "Cozy_Timeline", "Cozy_CutList", "Cozy_Tree", "Cozy_ShopPacket", "Cozy_Render", "Cozy_Notes"],
        "Relief": ["Cozy_ReliefLibrary", "Cozy_ReliefTools", "Cozy_CozyCreate"],
        "Joinery": ["Cozy_Joints"],
        "CAM": ["Cozy_CAM", "Cozy_Libraries", "Cozy_DoorCAM"],
        "Vector": ["Cozy_VectorJob", "Cozy_VectorCAM", "Cozy_Import", "Cozy_Nest", "Cozy_Tile", "Cozy_Quote", "Cozy_Fixtures", "Cozy_ExportMesh",
                   "Cozy_ReliefVectors"],
        "Verify": ["Cozy_Preflight", "Cozy_Health", "Cozy_Plugins", "Cozy_SpaceMouse", "Cozy_Look", "Cozy_UndoLook"],
    }

    def Initialize(self):
        import cozy_commands  # noqa: F401  (registers the commands)
        import cozy_m3_commands  # noqa: F401  (M3: the Vector tab - generic panels over the engine's own /api)
        for tab, cmds in self.TABS.items():
            self.appendToolbar(f"Cozy {tab}", cmds)
            self.appendMenu(["Cozy", tab], cmds)

    def Activated(self):
        try:
            import cozy_commands
            cozy_commands.on_activated()
        except Exception as e:  # the workspace extras must never stop the workbench loading
            import FreeCAD
            FreeCAD.Console.PrintWarning(f"Cozy workspace: {e}\n")

    def Deactivated(self):
        pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(OurCozyShopWorkbench())  # noqa: F821
