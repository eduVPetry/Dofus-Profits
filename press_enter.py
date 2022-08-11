from pynput.keyboard import Key, Controller, Listener
from time import sleep

def on_press(key):
	if key == Key.f1:
		return False
	else:
		keyboard.press(Key.enter)
		keyboard.release(Key.enter)
		sleep(0.1)

keyboard = Controller()

print("Rodando ...")

with Listener(on_press=on_press) as listener:
	listener.join()

print("Encerrando ...")
