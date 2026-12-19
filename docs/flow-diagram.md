# Pantry-to-Plate flow diagrams

Drawn from the code as built. For the planned target architecture, see
`backend-middleware-design.md`.

## Conversation flow

The LangGraph graph in `src/pantry_agent/core/graph.py`. Rounded boxes with a screen name
pause the conversation until the user answers.

```mermaid
flowchart TD
    START([Message or photo]) --> understand[understand<br/>read intent]

    understand -->|items, photo, saved list<br/>or purchase history| confirm_pantry(["confirm_pantry<br/>screen: PantryConfirm"])
    understand -->|recipe request| suggest[suggest<br/>search, rank, safety rules,<br/>write a missing dish]
    understand -->|anything else, or nothing on file| END([Reply and end])

    confirm_pantry -->|saved, no recipe chosen yet| suggest
    confirm_pantry -->|saved, recipe already chosen| check_items

    suggest -->|meal plan| pick_meals(["pick_meals<br/>screen: MealPlan"])
    pick_meals -->|one combined shop| check_items
    suggest -->|matches| pick_recipe(["pick_recipe<br/>screen: RecipeCardList"])
    suggest -->|nothing fits| END

    pick_recipe --> offer_sides(["offer_sides<br/>screen: SidesCarousel<br/>skipped if no sides suit"])
    offer_sides --> check_items(["check_items<br/>screen: ItemCheck<br/>skipped if nothing to ask"])
    check_items --> plan[plan<br/>gap, sourcing, trip optimizer,<br/>explanation]

    plan -->|options| choose_plan(["choose_plan<br/>screen: PlanComparison"])
    plan -->|nothing missing, or no store sells it| END

    choose_plan -->|in store: trip summary| END
    choose_plan -->|delivery or pickup| draft_order[draft_order<br/>cart and time slots]

    draft_order --> confirm_order(["confirm_order<br/>screen: CartReview"])
    draft_order -->|no slots open| END

    confirm_order -->|new time slot, or prices changed| confirm_order
    confirm_order -->|back| choose_plan
    confirm_order -->|cart can't be repaired| plan
    confirm_order -->|valid signed token: order placed| END
    confirm_order -->|bad token| END
```

At any screen, typing a new message or sending a photo goes back to `understand`. Those
arrows are left out to keep the diagram readable.

## System flow

```mermaid
flowchart LR
    web[Web app<br/>web/] <-->|HTTPS, A2UI over SSE| edge[API Management<br/>edge/apim-policy.xml]
    edge <-->|X-Edge-Key, X-Customer-Ref| http[FastAPI server<br/>adapters/http]
    http <--> session[AgentSession<br/>core/session.py]
    session <--> graph_[LangGraph<br/>core/graph.py]
    session --> ui[Screen composers<br/>core/ui]

    graph_ --> domain[Pure logic<br/>core/domain]
    graph_ --> ports{{Ports<br/>core/ports.py}}
    graph_ --> model{{Model client}}
    graph_ --> orders[Order gateway<br/>sample data only]
    session -->|photos| model

    ports --> sample[Sample catalog, stores,<br/>prices, stock]
    ports --> lakebase[(Lakebase Postgres<br/>pantry, profiles, checkpoints,<br/>review queue)]
    ports --> search[AI Search<br/>recipes by meaning, optional]
    ports --> maps[Azure Maps<br/>travel times]
    ui --> staticmap[Azure Maps image,<br/>or plain SVG]
    model --> gateway[Model gateway]
```

In local development (`PANTRY_DEV=1`) the web app talks to the server directly, and unless
configured otherwise, a scripted model and in-memory storage stand in for the gateway and
Lakebase. No real model, Databricks workspace or Azure service has been connected yet.
