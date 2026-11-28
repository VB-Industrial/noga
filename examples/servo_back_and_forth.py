"""Свободный стенд: 10 циклов servo между +0.1 и -0.1 радиана."""

from time import sleep

from leg import Leg


with Leg() as leg:
    leg.enable()
    for _ in range(10):
        for angle in (0.1, -0.1):
            for _ in range(50):  # около секунды; servo требует обновления команд
                leg.set_servo(angle=angle, velocity=0.0, kp=20.0, kd=0.0)
                sleep(0.02)
