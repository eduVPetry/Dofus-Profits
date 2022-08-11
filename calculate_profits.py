import json
from re import findall
from sys import exit, maxsize

def load_data(filename):
	with open(filename, 'r') as file:
		data = json.load(file)
	return data

def dump_data(data, filename):
	with open(filename, 'w') as file:
		json.dump(data, file)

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

def get_names_input(prompt='', end='\n'):
	pattern = r'\[(.+?)\]'
	names = findall(pattern, input(prompt))
	while not names:
		names = findall(pattern, input(prompt))
	print(end=end)
	return names

def get_item_info(profession_filename, item_name):
	items = load_data(profession_filename)
	item = items[item_name]
	return f'{item_name} ({item["level"]})\nPreço de Venda: {item["sell_price"]:,}\nCusto de Craft: {item["craft_cost"]:,}\nLucro: {item["profit"]:,}'

def show_items_info(profession_filename, item_names):
        print('\n\n'.join(get_item_info(profession_filename, item_name) for item_name in item_names))

def update_item(resources, recipes, items, item_name):
	craft_cost = 0
	for resource, quantity in recipes[item_name].items():
		craft_cost += resources[resource] * quantity
	items[item_name]['craft_cost'] = craft_cost
	items[item_name]['profit'] = items[item_name]['sell_price'] - craft_cost

def update_all_items(resources, updated_resources):
	for profession in PROFESSIONS:
		profession_filename = f'{server}/{profession}.json'
		items = load_data(profession_filename)
		recipes = load_data(f'recipes/{profession}.json')
		for item_name in items:
			for resource in recipes.get(item_name, {}):
				if resource in updated_resources:
					update_item(resources, recipes, items, item_name)
					break
		dump_data(items, profession_filename)

def get_profession():
	prof_option = get_integer_input('========== Escolha uma profissão ==========\n1. Alfaiate\n2. Escultor\n3. Fabricante\n4. Ferreiro\n5. Joalheiro\n6. Sapateiro\n7. Faz-tudo\n\n', 1, 7)
	return PROFESSIONS[prof_option-1]

def option1():
	profession = get_profession()
	profession_filename = f'{server}/{profession}.json'
	recipes_filename = f'recipes/{profession}.json'
	items = load_data(profession_filename)
	recipes = load_data(recipes_filename)
	resources = load_data(RESOURCES_FILENAME)

	item_names = get_names_input('Equipamentos ("[equip1] [equip2] [equip3] ...") para calcular: ')

	for item_name in item_names:
		if item_name not in items:
			items[item_name] = {}

	need_new_line = False
	for item_name in item_names:
		if 'level' not in items[item_name]:
			items[item_name]['level'] = get_integer_input(f'Level de [{item_name}]: ', 1, 200, '')
			need_new_line = True
	if need_new_line:
		print()
		need_new_line = False

	update_sell_prices = False
	if any('sell_price' in items[item_name] for item_name in item_names):
		update_sell_prices = get_bool_input('Deseja atualizar os preços dos equipamentos? [S/N] ')
	for item_name in item_names:
		if update_sell_prices or 'sell_price' not in items[item_name]:
			items[item_name]['sell_price'] = get_integer_input(f'Preço de venda de [{item_name}]: ', end='')
			need_new_line = True
	if need_new_line:
		print()
		need_new_line = False

	for item_name in item_names:
		if item_name not in recipes:
			recipes[item_name] = {}
			recipe_resources = get_names_input(f'Recursos ("[rec1] [rec2] [rec3] ...") da receita de [{item_name}]: ', '')
			quantities = input(f'Quantidades (separadas por espaço) de recursos da receita de [{item_name}]: ').strip().split(' ')
			for resource, quantity in zip(recipe_resources, quantities):
				recipes[item_name][resource] = int(quantity)
			print()

	update = get_bool_input('Deseja atualizar os preços dos recursos? [S/N] ')
	updated_resources = set()
	for item_name in item_names:
		for resource, quantity in recipes[item_name].items():
			if resource not in updated_resources and (update or resource not in resources):
				resources[resource] = get_integer_input(f'Preço de compra de [{resource}]: ', end='')
				need_new_line = True
				updated_resources.add(resource)
		update_item(resources, recipes, items, item_name)
	if need_new_line:
		print()

	update_all_items(resources, updated_resources)
	dump_data(items, profession_filename)
	show_items_info(profession_filename, item_names)
	dump_data(recipes, recipes_filename)
	dump_data(resources, RESOURCES_FILENAME)

def option2():
	profession_filename = f'{server}/{get_profession()}.json'
	items = load_data(profession_filename)
	sort_option = get_integer_input('========== Ordenar por ==========\n1. Lucro\n2. Level\n\n', 1, 2)
	sort_by = ('profit', 'level')[sort_option-1]
	sorted_item_names = sorted(items, key=lambda x: items[x][sort_by])
	show_items_info(profession_filename, sorted_item_names)

def option3():
	resources = load_data(RESOURCES_FILENAME)
	resources_to_update = get_names_input('Recursos ("[rec1] [rec2] [rec3] ...") a serem atualizados: ')
	for resource in resources_to_update:
		resources[resource] = get_integer_input(f'Preço de compra de [{resource}]: ', end='')
	updated_resources = set(resources_to_update)
	update_all_items(resources, updated_resources)
	dump_data(resources, RESOURCES_FILENAME)

def option4():
	resources = load_data(RESOURCES_FILENAME)
	sort_option = get_integer_input('========== Ordenar por ==========\n1. Ordem alfabética\n2. Preço\n\n', 1, 2)
	sorted_resource_names = sorted(resources, key=(None, resources.get)[sort_option-1])
	print('\n'.join(f'{resource}: {resources[resource]:,}' for resource in sorted_resource_names))

def option5():
	print('Encerrando...')
	exit(0)

print('======================== Dofus Profits ========================\n')

SERVERS = ('croca', 'ily')
server_option = get_integer_input('========== Servidor ==========\n1. Crocabulia\n2. Ilyzaelle\n\n', 1, 2, '')
server = SERVERS[server_option-1]

RESOURCES_FILENAME = f'{server}/recursos.json'
MENU_OPTIONS = (option1, option2, option3, option4, option5)
PROFESSIONS = ('alfaiate', 'escultor', 'fabricante', 'ferreiro', 'joalheiro', 'sapateiro', 'faz-tudo')

while True:
	menu_option = get_integer_input('\n========== Menu ==========\n1. Calcular lucros\n2. Ver itens\n3. Atualizar recursos\n4. Ver recursos\n5. Encerrar\n\n', 1, 5)
	MENU_OPTIONS[menu_option-1]()
