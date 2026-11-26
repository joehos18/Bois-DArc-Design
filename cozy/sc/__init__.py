"""Bois D'Arc Design R2: the SolidCraft fork is the front end, this engine is the back end.

cozy.sc.door_script  the frame-and-panel door as a SolidCraft command script (named cut features, constrained sketches, our metadata)
cozy.sc.expr         SolidCraft parameter expressions, evaluated strictly in inches (anything ambiguous is refused)
cozy.sc.importer     SolidCraft JSON export -> our component model, PROVED against SolidCraft's own kernel numbers
cozy.sc.parttype     an imported design as a part type, so Design / CozyBody / from_model / door_cam run unchanged
cozy.sc.cli          finds and runs solidcraft-cli (our fork's build first, the portable 0.15.0 second); never opens a window"""
META_KEY = "com.ourcozyshop.cozy"
