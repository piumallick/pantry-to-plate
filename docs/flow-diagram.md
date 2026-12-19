# Pantry-to-Plate flow diagrams

Drawn from the code as built. For the planned target architecture, see
`backend-middleware-design.md`.

## Conversation flow

The LangGraph graph in `src/pantry_agent/core/graph.py`. Rounded boxes with a screen name
pause the conversation until the user answers.

```mermaid
flowchart TD
    START([Message or photo]) --> understand[understand<br/>read intent and any<br/>allergies, diet, household size]

    understand -->|items, photo, saved list<br/>or purchase history| confirm_pantry(["confirm_pantry<br/>screen: PantryConfirm"])
    understand -->|recipe or meal plan request| suggest[suggest<br/>search, rank, safety rules,<br/>write a missing dish]
    understand -->|only preferences, anything else,<br/>or nothing on file| END([Reply and end])

    confirm_pantry -->|saved, nothing chosen yet| suggest
    confirm_pantry -->|saved, already cooking or planning| check_items

    suggest -->|meal plan| pick_meals(["pick_meals<br/>screen: MealPlan"])
    pick_meals -->|one combined shop| check_items
    suggest -->|matches| pick_recipe(["pick_recipe<br/>screen: RecipeCardList"])
    suggest -->|nothing fits| END

    pick_recipe --> offer_sides(["offer_sides<br/>screen: SidesCarousel<br/>skipped if no sides suit"])
    offer_sides --> check_items(["check_items<br/>screen: ItemCheck<br/>skipped if nothing to ask"])
    check_items --> plan[plan<br/>gap, sourcing, trip optimizer,<br/>explanation]

    plan -->|options| choose_plan(["choose_plan<br/>screen: PlanComparison"])
    plan -->|nothing missing, or no store sells it| END
    check_items -->|recipe no longer fits diet or allergies| END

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

## Preferences from chat

Said in chat, allergies, diet and household size are saved unless the customer says not to.

```mermaid
flowchart TD
    msg([Chat message]) --> found{Says something<br/>about themselves?}
    found -->|no| carry([Carry on with the request])
    found -->|yes| keep{Asked not to save?<br/>e.g. just for today}
    keep -->|no| save[(Saved profile)]
    keep -->|yes| chat[Kept for this chat only]
    save --> note[Confirm on screen]
    chat --> note
    note --> carry
    form([Allergies and diet form]) <--> save
```

Chat adds allergies but never removes them; removal is done in the form. The customer is told
about any allergy the app can't filter for, and it isn't saved. Recipes, sides, swaps and
products are all checked against the saved and this-chat preferences.

## System flow

```mermaid
flowchart LR
    web[Web app<br/>web/] <-->|HTTPS: A2UI over SSE,<br/>settings, shelf reports| edge[API Management<br/>edge/apim-policy.xml]
    edge <-->|X-Edge-Key, X-Customer-Ref| http[FastAPI server<br/>adapters/http]
    http <--> session[AgentSession<br/>core/session.py]
    session <--> graph_[LangGraph<br/>core/graph.py]
    session --> ui[Screen composers<br/>core/ui]

    graph_ --> domain[Pure logic<br/>core/domain]
    graph_ --> ports{{Ports<br/>core/ports.py}}
    graph_ --> model{{Model client}}
    graph_ --> orders[Order gateway<br/>sample data only]
    session -->|photos| model

    session -->|settings, shelf reports,<br/>delete my data| ports
    ports --> sample[Sample catalog, stores,<br/>prices, offers, stock]
    ports --> lakebase[(Lakebase Postgres<br/>pantry, profiles, events,<br/>checkpoints, review queue)]
    lakebase --> report[events_report<br/>funnel and missing items]
    lakebase -->|recent shelf reports<br/>lower stock chance| sample
    ports --> search[AI Search<br/>recipes by meaning, optional]
    ports --> maps[Azure Maps<br/>travel times]
    ui --> staticmap[Azure Maps image,<br/>or plain SVG]
    model --> gateway[Model gateway]
```

In local development (`PANTRY_DEV=1`) the web app talks to the server directly, and unless
configured otherwise, a scripted model stands in for the gateway. Instead of Lakebase,
preferences, events and the review queue go to local files; pantry and chats are held in
memory. No real model, Databricks workspace or Azure service has been connected yet.
