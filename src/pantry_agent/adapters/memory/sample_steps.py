"""Cooking methods for the sample recipes, written for four servings."""

STEPS: dict[str, tuple[str, ...]] = {
    "rcp:saffron_chicken_rice": (
        "Soak the saffron in 2 tbsp of hot water.",
        "Brown the salted chicken thighs in a lidded pan, then set them aside.",
        "Soften the chopped onion, stir in the rice, then add 3.5 cups of water and the saffron.",
        "Nestle in the chicken, cover and simmer for 25 minutes.",
        "Check the chicken has reached 74°C / 165°F, then rest for 5 minutes.",
    ),
    "rcp:tomato_spaghetti": (
        "Boil the spaghetti in salted water until just tender.",
        "Gently fry the sliced garlic, add the chopped tomatoes and cook for 10 minutes.",
        "Toss the pasta in the sauce with a splash of its cooking water.",
    ),
    "rcp:peanut_noodles": (
        "Boil the spaghetti, keeping a cup of the water.",
        "Whisk the peanut butter, grated garlic and enough hot water to make a sauce.",
        "Toss the noodles in the sauce and top with sliced cucumber.",
    ),
    "rcp:pineapple_upside_down_cake": (
        "Heat the oven to 180°C / 350°F. Melt half the butter with the brown sugar in a cake pan.",
        "Lay pineapple slices over the butter and sugar.",
        "Beat the sugar and remaining butter, add the eggs and milk, then fold in the flour, "
        "baking powder and salt.",
        "Spread over the fruit and bake for about 40 minutes, until a skewer comes out clean.",
        "Cool for 10 minutes before turning out.",
    ),
    "rcp:mango_lassi": (
        "Peel the mangoes, cut the flesh from the stones and chop it.",
        "Blend with the yogurt and milk until smooth.",
        "Taste, add the sugar if you like, and blend again. Add a splash of water if too thick.",
        "Serve cold, or keep in the fridge and drink the same day.",
    ),
    "rcp:cucumber_raita": (
        "Grate the cucumber and squeeze out the water.",
        "Stir into the yogurt with salt and chill until serving.",
    ),
    "rcp:tomato_cucumber_salad": (
        "Chop the tomatoes and cucumber.",
        "Salt them and toss just before serving.",
    ),
    "rcp:vegetable_fried_rice": (
        "Cook the rice and let it cool. Refrigerate it if you are not using it within an hour.",
        "Stir-fry the diced carrot, pepper and garlic in oil.",
        "Push them aside and scramble the eggs until set.",
        "Add the rice and soy sauce and fry until piping hot.",
    ),
    "rcp:chickpea_curry": (
        "Fry the chopped onion and garlic in oil, then stir in the curry powder.",
        "Add the tomatoes and cook until soft.",
        "Add the drained chickpeas and coconut milk and simmer for 20 minutes. Salt to taste.",
    ),
    "rcp:lentil_soup": (
        "Soften the chopped onion, carrot and garlic with the cumin.",
        "Add the rinsed lentils and 6 cups of water.",
        "Simmer for 30 minutes, then season with salt and lemon.",
    ),
    "rcp:palak_paneer": (
        "Fry the cumin, chopped onion and ginger.",
        "Add the tomato and spinach and cook until wilted, then blend.",
        "Simmer with the cubed paneer for 10 minutes. Finish with cream and salt.",
    ),
    "rcp:mushroom_pasta": (
        "Boil the spaghetti in salted water.",
        "Fry the sliced mushrooms until browned, then add the garlic.",
        "Pour in the cream and simmer for 3 minutes.",
        "Toss with the pasta, black pepper and parmesan.",
    ),
    "rcp:shrimp_stir_fry": (
        "Stir-fry the broccoli in oil with a splash of water.",
        "Add the garlic, ginger and shrimp and cook until the shrimp are pink all through.",
        "Stir in the soy sauce and honey.",
    ),
    "rcp:tofu_stir_fry": (
        "Press the tofu dry, cube it and fry in oil until golden.",
        "Stir-fry the broccoli, pepper and garlic.",
        "Return the tofu and toss with the soy sauce.",
    ),
    "rcp:beef_tacos": (
        "Brown the beef with the chopped onion, cumin and salt until no pink remains "
        "(71°C / 160°F).",
        "Warm the tortillas.",
        "Fill with the beef, tomato, lettuce, cheese and a squeeze of lime.",
    ),
    "rcp:bean_quesadillas": (
        "Mash the drained beans lightly.",
        "Spread over half the tortillas, add cheese and pepper, and top with the rest.",
        "Toast in a dry pan until crisp and the cheese has melted.",
    ),
    "rcp:potato_curry": (
        "Fry the cumin and chopped onion in oil.",
        "Add the turmeric, tomatoes and salt.",
        "Add the cubed potatoes and a cup of water, cover and cook for 20 minutes.",
    ),
    "rcp:french_toast": (
        "Whisk the eggs and milk.",
        "Soak the bread briefly on both sides.",
        "Fry in butter until golden and set in the middle. Serve with honey.",
    ),
    "rcp:banana_oatmeal": (
        "Simmer the oats in the milk for 5 minutes, stirring.",
        "Top with sliced banana and honey.",
    ),
    "rcp:garlic_bread": (
        "Mash the butter with the crushed garlic and salt.",
        "Spread on the bread and bake at 200°C / 400°F for 8 minutes.",
    ),
    "rcp:green_salad": (
        "Wash and tear the lettuce and slice the cucumber.",
        "Dress with oil, lemon juice and salt.",
    ),
    "rcp:roasted_potatoes": (
        "Heat the oven to 220°C / 425°F.",
        "Toss the potato chunks with oil, garlic, salt and pepper.",
        "Roast for 35 minutes, turning once.",
    ),
}
