"""
The activation wizard: start a response from an IFRC GO event (docs/v2/04-workflows.md §2.2).

routes.py: /emergency/activate (pick a GO event, check the prefilled details, choose the
setup steps), /emergency/<id>/setup (the "setting up" panel, polled while steps run).
steps.py: the setup steps (Slack channel, GitHub repo, Dropbox folder, checklist), each
an `emergency_setup_step` job with its status in the emergency_setup_step table.
"""
