"""
Regional crop projects, CRAFT-style (CROP_ENGINE.md, *Regional projects*): a project file names the region and its
units, the grid and crop mask, the crops, the engines, the season and sowing rule, the weather (observed years, the
hindcast, the outlook), the aggregation and the outputs; the planner turns it into jobs on the queue (crop_engine/jobs)
and the aggregator writes county tables, hindcast scores and a grid.json in the Crop outlook tab's format.

The cells, their weather, soil and sowing, and the county sums are crop_engine/grid.py's (and crop_engine/hindcast.py's
past forecasts): this package only splits the work and gathers it.

  spec.py       the project file → Project
  engines.py    the engines a project can name (aquacrop, dssat; others by name once registered)
  prepare.py    the cells' weather per mode, stored once (job kind regional.prepare)
  runner.py     an engine on a chunk of cells (job kind regional.simulate)
  planner.py    a project → jobs
  aggregate.py  the parts → normal, hindcast scores, county tables, grid.json
  __main__.py   python -m crop_engine.regional run|plan|submit|aggregate PROJECT --mode normal|hindcast|outlook
"""
