# EcoNet Away for Home Assistant

Adds a switch for the **I'm Away** button of the Rheem EcoNet app. On is away, off is home.

It works next to Home Assistant's built-in [Rheem EcoNet](https://www.home-assistant.io/integrations/econet) integration and does not replace it. It has no sign-in of its own.

## Install

1. Set up the built-in Rheem EcoNet integration.
2. Add this repository to the Marketplace as a custom repository, type Integration, and install it.
3. Restart Home Assistant.
4. Go to **Settings > Devices & services > Add integration** and choose **EcoNet Away**.

You get one switch per EcoNet location, such as `switch.thermostat_away`.

## How it works

Away belongs to a location, not to one device. The EcoNet app publishes `{"location_id": ..., "@AWAY": true}` and the cloud then changes the equipment in that location. This integration sends the same message over the connection the EcoNet integration already has. What away does to the temperature is set in the EcoNet app.

It reads some private parts of the EcoNet integration and its `pyeconet` library, so an update there can break it. If that happens, only this switch stops working.

The message format was found by [kfiducia](https://github.com/kfiducia/pyeconet/pull/1). Not affiliated with Rheem.
