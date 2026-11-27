# Intelligent Octopus Go and Solis Battery Control for Home Assistant

Discovers Octopus binary sensors for intelligent dispatch to form a chargin schedule for your battery so that you don't end up pushing battery charge into your car.

A bit like : https://github.com/Moondevil-ha/solis-smart-charging

but just a little bit decoupled.

Used with the solis control, but you can tweak this to call any service.

I've included the .vscode settings to get you going quickly and some tests to help you see what it does and to provide a place to start with your extensions.

use a virual environment!

use the toml for dependencies!

The python for pyscript is in the `pyscript` folder. Copy *just* the `octopus_to_solis.py` to your Home Assistant pyscript folder.

Simply call with `pyscript.octopus_to_solis` - no extra arguments needed.

You can control which intelligent dispatch sensors to use if you don't want to auto discover.
