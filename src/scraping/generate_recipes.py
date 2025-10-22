import json

# Read the equipment data
with open('equipments.json', 'r', encoding='utf-8') as f:
    equipment_data = json.load(f)

# Read the resources data
with open('resources.json', 'r', encoding='utf-8') as f:
    resources_data = json.load(f)

# Read the consumables data
with open('consumables.json', 'r', encoding='utf-8') as f:
    consumables_data = json.load(f)

# Create mapping of item IDs to names
item_id_to_name = {}
for equipment in equipment_data['items']:
    item_id_to_name[equipment['ankama_id']] = equipment['name']
for resource in resources_data['items']:
    item_id_to_name[resource['ankama_id']] = resource['name']
for consumable in consumables_data['items']:
    item_id_to_name[consumable['ankama_id']] = consumable['name']

# Create the recipes dictionary for each profession
professions = ["alfaiate","escultor","fabricante","faz-tudo","ferreiro","joalheiro","sapateiro"]
recipes = {}
for profession in professions:
    recipes[profession] = {}

# map profession to its item types
profession_to_item_type = {
    "alfaiate": ["Capa", "Chapéu", "Túnica de Coletor"],
    "escultor": ["Arco", "Bastão", "Estandarte de Coletor", "Varinha"],
    "fabricante": ["Couraças de Coletor", "Escudo", "Prismaradita", "Troféu"],
    "faz-tudo": ["Baús de Coletor", "Chave", "Item de criação"],
    "ferreiro": ["Adaga", "Adagas de Coletor", "Espada", "Gadanha", "Lança", "Machado", "Martelo", "Pá", "Picareta"],
    "joalheiro": ["Amuleto", "Anel", "Ferros de Coletor"],
    "sapateiro": ["Alforjes de Coletor", "Botas", "Cinto"]
}

# reverse the profession_to_item_type dictionary
item_type_to_profession = {_type: prof for prof, _types in profession_to_item_type.items() for _type in _types}

# Process each equipment item
for item in equipment_data['items']:
    # Skip items without recipes
    if not item.get('recipe'):
        continue
        
    # Create recipe dictionary for this equipment
    recipe_dict = {}
    for resource in item['recipe']:
        resource_id = resource["item_ankama_id"]
        resource_name = item_id_to_name[resource_id]
        recipe_dict[resource_name] = resource['quantity']

    # Get profession from item type
    item_type = item['type']['name']
    profession = item_type_to_profession.get(item_type)
    if profession is None:
        continue

    # Add to recipes with equipment name as key
    recipes[profession][item['name']] = {
        'level': item['level'],
        'recipe': recipe_dict
    }

# Write the recipes to each profession's file
for profession in professions:
    with open(f'recipes/{profession}.json', 'w', encoding='utf-8') as f:
        json.dump(recipes[profession], f, indent=4, ensure_ascii=False) 
