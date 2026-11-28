"""Демонстратор: компенсируем наклон бедра вокруг Y углом колена."""

from leg import Config, Leg


config = Config.bench()
# Оси датчика: X вниз, Y вперёд, Z вправо. Приводим к осям бедра.
config.imu["prosthetic_thigh"]["sensor_to_thigh"] = (0.5, 0.5, 0.5, -0.5)

with Leg(config) as leg:
    leg.enable()
    for state in leg.loop(50):
        rpy = state.prosthetic_thigh.rpy
        roll, pitch, yaw = rpy.value  # радианы; pitch — поворот вокруг Y
        leg.set_servo(angle=-pitch, velocity=0.0, kp=20.0, kd=0.0)
