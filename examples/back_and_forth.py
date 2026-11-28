"""Свободный стенд: 10 циклов между +0.1 и -0.1 радиана."""

from time import sleep

from leg import Leg


with Leg() as leg:
    leg.enable()
    for _ in range(10):
        leg.set_position(0.1)
        sleep(1)
        leg.set_position(-0.1)
        sleep(1)
