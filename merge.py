import json
from pathlib import Path
from sys import exit, maxsize

def get_integer_input(prompt='', low=0, high=maxsize, end='\n'):
	inp = input(prompt).strip()
	while not (inp.isdigit() and low <= int(inp) <= high):
		inp = input(prompt).strip()
	print(end=end)
	return int(inp)

def get_bool_input(prompt='', end='\n'):
	inp = input(prompt).strip().lower()
	while inp not in {'s', 'n'}:
		inp = input(prompt).strip().lower()
	print(end=end)
	return inp == 's'

FOLDERS = ('croca', 'ily', 'recipes')
folder_option = get_integer_input('Deseja fundir arquivos de qual pasta?\n1. croca\n2. ily\n3. recipes\n\n', 1, 3, '')
folder = FOLDERS[folder_option-1]
merge_check = get_bool_input(f'\nTem certeza de que deseja fundir arquivos da pasta {folder.upper()}? [S/N] ')
if not merge_check:
	exit(0)

DOWNLOADS_PATH = Path.home() / 'Downloads'
PROFESSIONS_PATH = Path.home() / 'Desktop' / 'Dofus' / 'Dofus Profits' / folder

for profession_file in PROFESSIONS_PATH.iterdir():
	path = DOWNLOADS_PATH / profession_file.name
	if path.exists() and path.is_file():
		with path.open() as most_recent_file:
			most_recent_data = json.load(most_recent_file)

		with profession_file.open('r+') as original_file:
			original_data = json.load(original_file)
			original_file.seek(0)
			json.dump({**original_data, **most_recent_data}, original_file)
			original_file.truncate()

		path.unlink()
