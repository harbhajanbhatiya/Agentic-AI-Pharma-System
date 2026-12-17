from app.config import OLLAMA_ENDPOINT, OLLAMA_MODEL, OLLAMA_TIMEOUT
from typing import TypedDict

from langchain_ollama import ChatOllama
from langchain_core.messages import (BaseMessage,HumanMessage,SystemMessage,AIMessage)
from langchain_core.runnables import RunnableConfig
from langgraph.graph import (StateGraph,START,END)
from uuid import uuid4
from app.schemas.intent import UserIntent
from app.schemas.order import OrderExtraction
from app.schemas.inventory import InventoryBatchResult
from app.agents.inventory_agent import run_inventory_agent_batch
from app.agents.safety_agent import run_safety_agent
from app.schemas.order_validation import OrderValidationResult, OrderItemValidation
import sqlite3
import threading

from pathlib import Path
from langgraph.checkpoint.sqlite import SqliteSaver
from typing import Annotated
from langgraph.graph.message import add_messages
import re
from app.services.inventory_service import check_inventory, check_inventory_by_product_id
from app.services.medicine_clarification_service import (
    build_clarification_response,
    catalogue_product_page,
    extract_strength
)
from app.services.agent_cart_service import (
    add_agent_selected_product,
    add_agent_selected_products
)
from app.services.checkout_validation_service import (
    validate_payment_eligibility
)

from app.services.cart_service import (
    get_customer_carts,
    get_cart
)

from time import perf_counter

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from app.services.cart_service import get_checkout_snapshot

from app.services.order_extraction_service import (
    extract_explicit_order,
    extract_simple_medicine_order,
    extract_catalogue_batch,
    is_multi_item_request,
    clarification_result,
    parse_quantity,
    NUMBER_PATTERN
)

from app.agents.order_tracking_agent import OrderTrackingAgent

from app.services.confirmation_service import (
    stamp_confirmation
)

from app.services.brand_recognition_service import (
    build_unavailable_brand_response
)




# ============================================================
# LLM
# ============================================================
llm = ChatOllama(
    model=OLLAMA_MODEL,
    base_url=OLLAMA_ENDPOINT,
    client_kwargs={"timeout": OLLAMA_TIMEOUT},
    temperature=0,
    num_ctx=4096,
    num_thread=4,
    keep_alive="5m"
)


# ============================================================
# STRUCTURED OUTPUT MODELS
# ============================================================

intent_llm = ChatOllama(
    model=OLLAMA_MODEL,
    base_url=OLLAMA_ENDPOINT,
    client_kwargs={"timeout": OLLAMA_TIMEOUT},
    temperature=0,
    num_ctx=4096,
    num_thread=4,
    keep_alive="5m",
    num_predict=192
).with_structured_output(UserIntent)


order_llm = ChatOllama(
    model=OLLAMA_MODEL,
    base_url=OLLAMA_ENDPOINT,
    client_kwargs={"timeout": OLLAMA_TIMEOUT},
    temperature=0,
    num_ctx=4096,
    num_thread=4,
    keep_alive="5m",
    num_predict=384
).with_structured_output(OrderExtraction)


def invoke_chat_model(model, messages):
    from app.services.recovery_service import ollama_circuit_open

    try:
        unavailable = ollama_circuit_open()
    except sqlite3.Error:
        unavailable = False
    if unavailable:
        raise ConnectionError("Ollama recovery is pending.")
    return model.invoke(messages)


# ============================================================
# PROMPTS
# ============================================================
INTENT_SYSTEM_PROMPT = """
You are PharmAgent, a pharmacy conversational assistant.
Classify the latest customer message using the UserIntent schema.
Use conversation history only to resolve relevant references.

INTENTS:

ORDER:
The customer explicitly wants to purchase a specific medicine.
Missing quantity, strength, or an unknown medicine name does not
change ORDER into another intent.
Examples:
"I need 2 Crocin"
"I want Paracetamol"
"Give me 3 strips of Dolo 650"
"mujhe Crocin ki 2 strips chahiye"

MEDICINE_ADVICE:
The customer describes symptoms, requests medical information,
or asks which medicine may help.
Examples:
"What is Paracetamol used for?"
"Can I take Dolo 650 for headache?"
"Suggest medicine for fever"
"mujhe sardi aur khansi hai"
"मुझे बुखार है"
"मला ताप आला आहे"
"डोके दुखत आहे"
"क्या मैं Dolo ले सकता हूँ?"
"मी Paracetamol घेऊ शकतो का?"


REFILL:
The customer wants to reorder a previously purchased or regular
medicine. Never invent their previous medicine.

ORDER_STATUS:
The customer asks about an existing order, shipment, delivery,
or order history.

GENERAL:
Greetings, thanks, and ordinary conversation.

UNKNOWN:
The intention cannot be reliably determined.

EXTRACTION RULES:
- Extract only explicitly mentioned medicine names.
- Preserve brand names, strengths, and product prefixes.
- Never put symptoms into the medicine field.
- Extract purchase quantity only when explicitly provided.
- Convert number words into integers.
- Understand English, Hindi and Marathi purchase requests.
- Convert explicit Hindi and Marathi quantity words:
  एक=1, दो=2, दोन=2, तीन=3, चार=4,
  पांच=5, पाँच=5, पाच=5, छह=6, सहा=6,
  सात=7, आठ=8, नौ=9, नऊ=9, दस=10, दहा=10.
- Preserve medicine identity, brand and strength.
- Transliterate medicine names only when confident.
- Never substitute a different medicine.
- Ask for clarification when the medicine name,
  quantity or strength is uncertain.
- Exclude negated and hypothetical requests
  in every supported language.
- Never confuse medicine strength with purchase quantity.
- Use null for missing medicine or quantity.
- Extract symptoms into the symptoms list.
- Understand English, Hindi, Marathi, Hinglish,
  Romanized Marathi and mixed-language requests.
- Preserve medicine names and explicit strengths.
- Understand Hindi and Marathi quantity words.
- Distinguish purchase requests from medical questions.
- Never treat a negated purchase as authorization.
- Do not invent missing information.

MEDICINE ADVICE:
Provide general medicine information only when appropriate.
Suggested medicines must be relevant and non-personalized.
If information is insufficient or symptoms are serious,
leave suggestions empty and include an appropriate caution.
Never diagnose, prescribe, guarantee a cure, or assume suitability.
Never recommend prescription-only treatment for self-medication.

SAFETY:
Medicine advice is not purchase authorization.
Do not classify questions, hypothetical requests, or negated
purchase requests as confirmed orders.
Never approve prescriptions, claim stock availability,
or execute purchases yourself.
Inventory and prescription validation happen separately.

OUTPUT:
MULTILINGUAL EXAMPLES:

"मुझे दो Dolo चाहिए"
medicine="Dolo", quantity=2, dosage=null

"मला तीन Paracetamol 500 mg tablets हव्यात"
medicine="Paracetamol", quantity=3,
dosage="500 mg", unit="tablets"

"मला दोन Cetirizine पाहिजेत"
medicine="Cetirizine", quantity=2

"मुझे Dolo नहीं चाहिए"
Return empty items.

"मला Paracetamol नको आहे"
Return empty items.

"मला ताप आला आहे"
Return empty items.
Return only the UserIntent schema.
Use suggested_medicines only for MEDICINE_ADVICE.
Use empty lists when symptoms or suggestions do not apply.
Keep user_message_summary concise.
"""




ORDER_SYSTEM_PROMPT = """
Extract explicit medicine purchase requests from the latest
customer message using the OrderExtraction schema.

Extract medicines only from the current customer message.

Do not infer medicines from previous conversations.
Do not invent additional medicine entries.
Do not repeat a medicine unless explicitly requested again.
Never transfer the quantity of one medicine to another.

If the request refers to an unidentified previous medicine,
ask the customer to provide its complete name.

For each requested medicine extract:
- medicine: exact medicine name
- dosage: explicitly mentioned strength
- quantity: explicitly requested positive integer
- unit: explicitly mentioned tablet, capsule, strip, bottle, etc.

RULES:
- Preserve brand names, manufacturers, and product prefixes.
- DEMO is part of the product name when supplied.
- Never replace a brand with its generic ingredient.
- Extract every explicitly requested medicine separately.
- Convert number words into integers.
- Never confuse strength with purchase quantity.
- Never invent quantity, strength, or dosage form.
- Use null for missing optional fields.
- Recommendations and medical questions are not purchase requests.
- Exclude negated, cancelled, and hypothetical purchases.
- If uncertain, set needs_clarification=True and ask a question.
- If no purchase is requested, return empty items.
- Do not check inventory, approve prescriptions, or place orders.

EXAMPLES:


"मुझे दो Dolo चाहिए"
"मला दोन Dolo पाहिजेत"
"मुझे तीन Paracetamol 500 mg tablets चाहिए"
"मला दोन Cetirizine tablets हव्यात"
"mala don Dolo pahijet"

"I need 2 DEMO Paracetamol 500 mg tablets"
medicine="DEMO Paracetamol", dosage="500 mg",
quantity=2, unit="tablets"

"I need 3 Dolo 650 tablets"
medicine="Dolo 650", quantity=3, unit="tablets"

"I need two Crocin and three Cetirizine 10 mg tablets"
Extract two separate items with their respective quantities.

"I need Paracetamol"
medicine="Paracetamol", quantity=null

"What is Dolo 650 used for?"
Return empty items.

Return only the OrderExtraction schema.
"""

# ============================================================
# GRAPH STATE
# ============================================================

class ChatState(TypedDict):


    messages: Annotated[
        list[BaseMessage],
        add_messages
    ]

    intent: UserIntent | None

    extracted_order: OrderExtraction | None

    inventory_result: InventoryBatchResult | None

    order_validation: OrderValidationResult | None

    pending_order: dict | None

    reorder_snapshot: list[dict] | None

    response: str


# ============================================================
# NODE 1
# INTENT CLASSIFIER
# ============================================================
def get_recent_context(
    state: ChatState,
    max_messages: int = 8,
    max_chars: int = 6000
):

    messages = state.get("messages", [])

    selected = []

    total_chars = 0

    for message in reversed(messages):

        content = str(message.content)

        size = len(content)

        if selected and (
            total_chars + size > max_chars
        ):
            break

        selected.append(message)

        total_chars += size

        if len(selected) >= max_messages:
            break

    return list(reversed(selected))



def classify_intent(state: ChatState):

    started = perf_counter()

    messages = get_recent_context(
        state,
        max_messages=4,
        max_chars=2500
    )

    latest_message = state["messages"][-1]

    text = str(latest_message.content).strip()


    simple_order = extract_explicit_order(text) or extract_catalogue_batch(text)

    if simple_order is None:

        simple_order = extract_simple_medicine_order(text)

    if simple_order is not None:

        print(
            f"[PERFORMANCE] Simple order intent: "
            f"{perf_counter() - started:.4f} seconds"
        )

        return {
            "intent": UserIntent(
                intent="ORDER"
            )
        }

    text = text.replace("’", "'")

    explicit_order = re.fullmatch(
        r"(?:please\s+)?"
        r"(?:i want to buy|"
        r"i would like to buy|"
        r"i want to order|"
        r"i would like to order|"
        r"buy|order)\s+"
        r"(?:[1-9]\d*|one|two|three|four|five|"
        r"six|seven|eight|nine|ten)\s+"
        r"[^?!\n]+",
        text,
        flags=re.IGNORECASE
    )

    explicit_demo_order = re.fullmatch(
        r"(?:please\s+)?"
        r"(?:i need|i want|i would like|add|get me)\s+"
        r"(?:[1-9]\d*|one|two|three|four|five|"
        r"six|seven|eight|nine|ten)\s+"
        r"demo\s+[^?!\n]+",
        text,
        flags=re.IGNORECASE
    )

    unsafe_or_uncertain = re.search(
        r"\b(if|whether|not|don't|cannot|can't|"
        r"should|recommend|suggest|symptoms|"
        r"pain|fever|headache|cough|cold|"
        r"instead|cancel|remove|delete|change|"
        r"replace|maybe|or|unless|without|"
        r"allergic|allergy|safe|but)\b",
        text,
        flags=re.IGNORECASE
    )

    if (
        (explicit_order or explicit_demo_order)
        and not unsafe_or_uncertain
    ):

        print(
            f"[PERFORMANCE] Direct order intent: "
            f"{perf_counter() - started:.2f} seconds"
        )

        return {
            "intent": UserIntent(
                intent="ORDER"
            )
        }

    result = invoke_chat_model(intent_llm, [
        SystemMessage(
            content=INTENT_SYSTEM_PROMPT
        ),
        *messages
    ])

    print(
        f"[PERFORMANCE] Intent classification: "
        f"{perf_counter() - started:.2f} seconds"
    )

    return {
        "intent": result
    }






def add_unambiguous_order_to_cart(
    state: ChatState,
    config: RunnableConfig,
    extracted_order,
    inventory_result
):



    customer_id = config["configurable"].get(
        "customer_id"
    )

    if not customer_id:

        return {
            "response": "Please log in again."
        }

    items = inventory_result.results

    if not items:
        return None

    trusted_methods = {"EXACT", "NORMALIZED"}
    # A verified catalogue identity is eligible when the customer's own
    # deterministic request supplied both the strength and dosage form.
    explicit = extract_simple_medicine_order(str(state["messages"][-1].content))
    if explicit and len(items) == 1 and explicit.items[0].dosage and explicit.items[0].unit:
        trusted_methods.update({"CATALOGUE_NAME", "ALIAS"})

    if not all(
        item.status == "AVAILABLE"
        and item.product_id
        and item.product_name
        and item.match_method in trusted_methods
        for item in items
    ):
        return None

    # Avoid automatically processing a partially
    # resolved multi-medicine request.

    if len(items) != len(extracted_order.items):
        return None


        # Voice orders must be confirmed before cart mutation.

    if (
        config["configurable"].get("source") == "voice"
        or len(extracted_order.items) > 1
    ):

        confirmed_items = []

        for item in items:

            confirmed_items.append({
                "product_id": item.product_id,
                "product_name": item.product_name,
                "quantity": item.requested_quantity,
                "action_id": str(uuid4())
            })

        lines = [
            "Please confirm the medicines I heard:\n"
        ]

        for index, item in enumerate(
            confirmed_items, start=1
        ):

            lines.append(
                f"{index}. {item['product_name']}\n"
                f"   Quantity: {item['quantity']}"
            )

        lines.append(
            "\nReply yes to add these medicines "
            "to your cart, or no to cancel."
        )

        return {
            "extracted_order": extracted_order,
            "inventory_result": inventory_result,
            "order_validation": None,
            "pending_order": {
                "stage": "CONFIRM_VOICE_ORDER",
                "medicine": confirmed_items[0]["product_name"],
                "quantity": confirmed_items[0]["quantity"],
                "items": confirmed_items
            },
            "response": "\n".join(lines)
        }

    user_message = state["messages"][-1]

    message_id = getattr(
        user_message,
        "id",
        None
    )

    if not message_id:
        return None

    added = []
    failed = []

    cart_id = None

    for index, item in enumerate(items):

        action_id = (
            f"direct:{customer_id}:"
            f"{message_id}:{index}"
        )

        try:

            result = add_agent_selected_product(
                customer_id=customer_id,
                product_id=item.product_id,
                product_name=item.product_name,
                quantity=item.requested_quantity,
                action_id=action_id
            )

            cart_id = result["cart_id"]

            if result["already_processed"]:

                added.append(
                    f"- {item.product_name}: "
                    "Already added for this request."
                )

            else:

                added.append(
                    f"- {item.requested_quantity} × "
                    f"{item.product_name}"
                )

        except ValueError as error:

            failed.append(
                f"- {item.product_name}: {error}"
            )

        except Exception:

            failed.append(
                f"- {item.product_name}: "
                "Unable to confirm the cart update. "
                "Please check your cart before retrying."
            )

    lines = []

    if added:

        lines.append(
            "Your cart has been updated:\n"
            + "\n".join(added)
        )

    if failed:

        lines.append(
            "The following items could not be "
            "confirmed:\n"
            + "\n".join(failed)
        )

    if not added:

        return {
            "extracted_order": extracted_order,
            "inventory_result": inventory_result,
            "pending_order": None,
            "response": "\n\n".join(lines)
        }

    lines.append(
        "Any required prescription checks will "
        "be completed before payment."
    )

    lines.append(
        "Would you like anything else?"
    )

    return {
        "extracted_order": extracted_order,
        "inventory_result": inventory_result,
        "order_validation": None,

        "pending_order": {
            "medicine": items[-1].product_name,
            "quantity": items[-1].requested_quantity,
            "product_id": items[-1].product_id,
            "product_name": items[-1].product_name,
            "cart_id": cart_id,
            "stage": "ADDED_TO_CART"
        },

        "response": "\n\n".join(lines)
    }

# ============================================================
# NODE 2
# ORDER HANDLER
# ============================================================
def order_handler(
    state: ChatState,
    config: RunnableConfig
):

    started = perf_counter()

    latest_message = next(
        (
            message
            for message in reversed(
                state.get("messages", [])
            )
            if isinstance(message, HumanMessage)
        ),
        None
    )

    if latest_message is None:

        return {
            "pending_order": None,
            "extracted_order": None,
            "inventory_result": None,
            "order_validation": None,
            "response": (
                "Please specify which medicines "
                "you want to order."
            )
        }

    latest_text = str(latest_message.content)

    # First attempt deterministic extraction.

    catalogue_batch = extract_catalogue_batch(latest_text)
    result = extract_explicit_order(latest_text) or catalogue_batch

    if result is None:

        result = extract_simple_medicine_order(
            latest_text
        )

    if result is not None:

        print(
            "[PERFORMANCE] Deterministic order extraction: "
            f"{perf_counter() - started:.4f} seconds"
        )

    elif is_multi_item_request(latest_text):

        # Do not allow an unverified multi-item LLM
        # extraction to reach automatic cart addition.

        result = clarification_result(
            "I couldn't reliably separate all the "
            "medicines in your request. "
            "Please request them individually."
        )

    else:

        # Complex single-item requests use the LLM.
        # Previous assistant messages are deliberately
        # excluded from new order extraction.

        result = invoke_chat_model(order_llm,
            [
                SystemMessage(
                    content=ORDER_SYSTEM_PROMPT
                ),
                HumanMessage(
                    content=latest_text
                )
            ]
        )

        # A single-item fallback must not invent
        # additional medicine entries.

        if len(result.items) > 1:

            result = clarification_result(
                "I couldn't reliably identify your "
                "medicine request. Please specify one "
                "medicine with its quantity and strength."
            )

        print(
            "[PERFORMANCE] LLM order extraction: "
            f"{perf_counter() - started:.2f} seconds"
        )

    # Step 2: Check clarification
    if result.needs_clarification or not result.items:
        return {
            "extracted_order": result,
            "inventory_result": None,
            "order_validation": None,
            "response": (
                result.clarification_question
                or "Please specify which medicine you want to order."
            )
        }


        # Preserve explicit DEMO orders with missing strength.
    if len(result.items) == 1:

        item = result.items[0]

        if (
            item.medicine.casefold().startswith("demo ")
            and item.quantity is not None
            and item.quantity > 0
            and not item.dosage
            and item.unit
        ):

            return {
                "extracted_order": result,
                "inventory_result": None,
                "order_validation": None,
                "pending_order": {
                    "stage": "SELECT_STRENGTH",
                    "medicine": item.medicine,
                    "quantity": item.quantity,
                    "form": item.unit,
                    "strength": None,
                    "strengths": [],
                    "product_id": None,
                    "missing_strength": True
                },
                "response": (
                    f"You requested {item.quantity} "
                    f"{item.medicine} {item.unit}.\n\n"
                    "Which strength would you like?"
                )
            }


    # Step 3: Validate quantities
    missing_quantity = [
        item.medicine
        for item in result.items
        if item.quantity is None
    ]

    if missing_quantity:

        medicines = ", ".join(missing_quantity)

        if len(result.items) == 1:

            item = result.items[0]

            if re.search(r"\bsome\s+", latest_text, re.IGNORECASE):
                query = " ".join(filter(None, (item.medicine, item.dosage, item.unit)))
                inventory = check_inventory(query, 1)
                candidates = inventory.get("candidates", [])
                if candidates:
                    return {
                        "pending_order": {
                            "medicine": item.medicine, "quantity": None,
                            "form": item.unit or "", "strength": item.dosage,
                            "stage": "SELECT_PRODUCT", "candidates": candidates,
                        },
                        "response": build_clarification_response(item.medicine, candidates, group_strengths=False),
                    }
                if inventory["status"] == "NOT_FOUND":
                    return {"pending_order": None, "response": inventory["message"]}

            return {
                "extracted_order": result,
                "inventory_result": None,
                "order_validation": None,
                "pending_order": {
                    "medicine": item.medicine,
                    "quantity": None,
                    "strength": item.dosage,
                    "form": item.unit or "",
                    "stage": "SELECT_QUANTITY"
                },
                "response": (
                    f"How many units of {item.medicine} "
                    "would you like?"
                )
            }

        return {
            "extracted_order": result,
            "inventory_result": None,
            "order_validation": None,
            "pending_order": None,
            "response": (
                f"Please specify the quantity for: {medicines}."
            )
        }
    # Step 4: Prepare inventory request

    invalid_quantities = [
        item.medicine
        for item in result.items
        if item.quantity is not None
        and item.quantity <= 0
    ]

    if invalid_quantities:

        medicines = ", ".join(invalid_quantities)

        return {
            "extracted_order": result,
            "inventory_result": None,
            "order_validation": None,
            "response": (
                f"Please provide a valid positive quantity "
                f"for: {medicines}."
            )
        }
    inventory_items = [
        {
            "medicine": " ".join(
                part for part in [
                    item.medicine,
                    item.dosage,
                    item.unit
                ]
                if part
            ),
            "quantity": item.quantity
        }
        for item in result.items
    ]

    # Step 5: Check inventory
    inventory_result = run_inventory_agent_batch(
        inventory_items
    )

    if catalogue_batch is not None:
        choices, unavailable = [], []
        for item, inventory in zip(result.items, inventory_result.results, strict=True):
            if inventory.status == "AMBIGUOUS":
                candidates = [candidate.model_dump() for candidate in inventory.candidates]
            elif inventory.status == "AVAILABLE":
                candidates = [{
                    "product_id": inventory.product_id, "product_name": inventory.product_name,
                    "match_method": inventory.match_method,
                }]
            else:
                unavailable.append(f"{item.medicine}: {inventory.message}")
                continue
            choices.append({"medicine": item.medicine, "quantity": item.quantity, "candidates": candidates})
        if not choices:
            return {"pending_order": None, "response": "\n".join(unavailable)}
        return advance_catalogue_batch(choices, [], unavailable)

        # Handle recognized but unavailable brands.
    if (
        len(result.items) == 1
        and len(inventory_result.results) == 1
        and inventory_result.results[0].status == "NOT_FOUND"
    ):

        brand_response = build_unavailable_brand_response(
            result.items[0].medicine
        )

        if brand_response:

            return {
                "extracted_order": result,
                "inventory_result": inventory_result,
                "order_validation": None,
                "pending_order": None,
                "response": brand_response
            }


    response_lines = []
    validation_items = []


    if config["configurable"].get("source") == "voice":

        results = inventory_result.results

        if len(results) != len(result.items):

            return {
                "pending_order": None,
                "response": (
                    "I couldn't resolve all the requested "
                    "medicines. Please repeat your order."
                )
            }

        if len(results) > 1 and any(
            item.status != "AVAILABLE"
            or not item.product_id
            or not item.product_name
            or item.match_method not in {
                "EXACT", "NORMALIZED"
            }
            for item in results
        ):

            lines = [
                "I couldn't safely resolve your entire order."
            ]

            for item in results:

                lines.append(
                    f"- {item.product_name or 'Unresolved medicine'}: "
                    f"{item.message}"
                )

            lines.append(
                "\nNothing has been added to your cart. "
                "Please request these medicines individually."
            )

            return {
                "extracted_order": result,
                "inventory_result": inventory_result,
                "pending_order": None,
                "response": "\n".join(lines)
            }

    for index, inventory_item in enumerate(inventory_result.results):

        if inventory_item.status != "AMBIGUOUS":
            continue

        original_item = result.items[index]

        candidates = [
            candidate.model_dump()
            for candidate in inventory_item.candidates
        ]

        strengths = sorted({
            strength
            for candidate in candidates
            if (
                strength := extract_strength(
                    candidate["product_name"]
                )
            )
        })

        pending = {
            "medicine": original_item.medicine,
            "quantity": original_item.quantity,
            "form": original_item.unit or "",
            "strength": original_item.dosage,
            "product_id": None,
            "stage": (
                "SELECT_STRENGTH"
                if len(strengths) > 1
                else "SELECT_PRODUCT"
            ),
            "strengths": strengths,
            "candidates": candidates,
            "action_id": str(uuid4()),
            "add_on_selection": (
                len(result.items) == 1 and not original_item.unit and not original_item.dosage
                and config["configurable"].get("source") != "voice"
            ),
        }

        return {
            "extracted_order": result,
            "inventory_result": inventory_result,
            "order_validation": None,
            "pending_order": pending,
            "response": build_clarification_response(
                original_item.medicine,
                candidates,
                group_strengths=pending["stage"] == "SELECT_STRENGTH",
            )
        }




    # Direct cart addition for unambiguous orders.

    direct_result = add_unambiguous_order_to_cart(
        state=state,
        config=config,
        extracted_order=result,
        inventory_result=inventory_result
    )

    if direct_result is not None:
        return direct_result

    # Confirm a single catalogue candidate without all the explicit details.

    if (
        len(result.items) == 1
        and len(inventory_result.results) == 1
    ):

        item = inventory_result.results[0]
        original_item = result.items[0]

        if (
            item.status == "AVAILABLE"
            and item.product_id
            and item.product_name
            and item.match_method in {
                "PARTIAL",
                "ALIAS",
                "CATALOGUE_NAME",
                "FUZZY"
            }
        ):

            return {
                "extracted_order": result,
                "inventory_result": inventory_result,
                "order_validation": None,

                "pending_order": {
                    "stage": "CONFIRM_PRODUCT",
                    "medicine": original_item.medicine,
                    "quantity": item.requested_quantity,
                    "product_id": item.product_id,
                    "product_name": item.product_name,
                    "action_id": str(uuid4())
                },

                "response": (
                    f"I found a possible match for "
                    f"{original_item.medicine}:\n\n"
                    f"{item.product_name}\n"
                    f"Quantity: {item.requested_quantity}\n\n"
                    "Is this the medicine you intended "
                    "to add to your cart? (yes/no)"
                )
            }


    approved_items = 0
    blocked_items = 0
    review_items = 0

    # Step 6: Inventory and safety validation
    for item in inventory_result.results:

        safety_result = None

        if item.status == "AVAILABLE":

            safety_result = run_safety_agent(
                product_id=item.product_id
            )

            decision = safety_result["decision"]

            prescription_status = safety_result.get(
                "prescription_status", "UNKNOWN"
            )

            validation_message = safety_result.get(
                "message", "Safety validation completed."
            )

            if decision == "CLEARED_FOR_NEXT_CHECK":
                approved_items += 1

            elif decision == "PRESCRIPTION_REQUIRED":
                blocked_items += 1

            else:
                review_items += 1

            stock_message = (
                f"{item.product_name}: "
                f"{item.requested_quantity} requested, "
                f"{item.available_quantity} available."
            )

            if decision == "PRESCRIPTION_REQUIRED":

                response_lines.append(
                    stock_message
                    + " Prescription required. Order is on hold "
                    "until a valid prescription is verified."
                )

            elif decision == "REVIEW_REQUIRED":

                response_lines.append(
                    stock_message
                    + " Prescription status is unverified. "
                    "Manual review is required. Order cannot "
                    "proceed automatically."
                )

            elif decision == "CLEARED_FOR_NEXT_CHECK":

                response_lines.append(
                    stock_message
                    + " Prescription policy check passed. "
                    "Pending remaining checkout validations."
                )

            else:

                response_lines.append(
                    stock_message
                    + " Safety validation returned an unexpected "
                    "result. Manual review required."
                )

            validation_items.append(
                OrderItemValidation(
                    product_id=item.product_id,
                    product_name=item.product_name,
                    requested_quantity=item.requested_quantity,
                    available_quantity=item.available_quantity,
                    inventory_status=item.status,
                    prescription_status=prescription_status,
                    safety_decision=decision,
                    validation_message=validation_message
                )
            )

        else:

            blocked_items += 1

            validation_items.append(
                OrderItemValidation(
                    product_id=item.product_id,
                    product_name=item.product_name,
                    requested_quantity=item.requested_quantity,
                    available_quantity=item.available_quantity,
                    inventory_status=item.status,
                    prescription_status="UNKNOWN",
                    safety_decision="NOT_CHECKED",
                    validation_message=item.message
                )
            )

            if item.status == "INSUFFICIENT_STOCK":

                response_lines.append(
                    f"{item.product_name}: "
                    f"Only {item.available_quantity} available, "
                    f"but {item.requested_quantity} requested."
                )

            elif item.status == "AMBIGUOUS":

                candidates = ", ".join(
                    candidate.product_name
                    for candidate in item.candidates
                )

                response_lines.append(
                    f"{item.requested_quantity} requested for "
                    f"{item.product_name or 'the medicine'}, "
                    f"but multiple products match: {candidates}. "
                    "Please specify the strength and dosage form."
                )

            elif item.status == "NOT_FOUND":

                response_lines.append(
                    "I couldn't find the requested medicine "
                    "in our catalogue.\n\n"
                    "Please check its spelling or provide "
                    "the complete brand name, generic name "
                    "and strength if known.\n\n"
                    "Would you like to search for another medicine?"
                )

            else:

                response_lines.append(
                    f"{item.product_name or 'Medicine'}: "
                    "Stock information is unavailable."
                )

    # Step 7: Determine overall order validation status
    if blocked_items > 0:
        order_status = "BLOCKED"

    elif review_items > 0:
        order_status = "REVIEW_REQUIRED"

    else:
        order_status = "READY"

    validation_message = {
        "READY": "All items passed inventory and prescription-policy checks.",
        "BLOCKED": "One or more items failed validation.",
        "REVIEW_REQUIRED": "One or more items require manual review."
    }[order_status]

    order_validation = OrderValidationResult(
        order_status=order_status,
        items=validation_items,
        total_items=len(validation_items),
        approved_items=approved_items,
        blocked_items=blocked_items,
        review_items=review_items,
        message=validation_message
    )

    response = "\n".join(response_lines)

    return {
        "extracted_order": result,
        "inventory_result": inventory_result,
        "order_validation": order_validation,
        "response": response
    }


# ============================================================
# NODE 3
# MEDICINE ADVICE HANDLER
# ============================================================

def medicine_advice_handler(state: ChatState):

    intent = state["intent"]

    symptoms = ", ".join(intent.symptoms)
    suggestions = intent.suggested_medicines

    if suggestions:
        medicine_names = ", ".join(suggestions)

        response = (
            f"For {symptoms}, possible medicine options are: "
            f"{medicine_names}. "
            "The system will verify availability and safety before "
            "any medicine is ordered.")

    else:
        response = (
            f"I understand you have {symptoms}. "
            "I need more information before suggesting a medicine.")

    return {"response": response}


# ============================================================
# NODE 4
# REFILL HANDLER
# ============================================================

def refill_handler(state: ChatState):

    return {
        "response": (
            "I can help with your refill. I need to check "
            "your previous order history first."
        )
    }


# ============================================================
# NODE 5
# ORDER STATUS HANDLER
# ============================================================
def order_status_handler(
    state: ChatState,
    config
):

    customer_id = config["configurable"].get(
        "customer_id"
    )

    if not customer_id:

        return {
            "response": "Please log in to view your orders."
        }

    message = state["messages"][-1].content

    agent = OrderTrackingAgent()

    response = agent.process(
        message=message,
        customer_id=customer_id
    )

    if response is None:

        response = (
            "I can retrieve your actual order details.\n\n"
            "Try one of these commands:\n"
            "- Show my orders\n"
            "- Track my order\n"
            "- Track order 21\n"
            "- Show my refund status"
        )

    return {
        "response": response
    }

# ============================================================
# NODE 6
# GENERAL CHAT HANDLER
# ============================================================

def general_handler(state: ChatState):

    return {
        "response": (
            "Hello! I can help you with medicine orders, "
            "refills, medicine information, and order status."
        )
    }


# ============================================================
# NODE 7
# UNKNOWN HANDLER
# ============================================================

def unknown_handler(state: ChatState):

    return {
        "response": (
            "I'm not sure what you need. You can ask me to "
            "order a medicine, check a refill, or get medicine information."
        )
    }


# ============================================================
# ROUTER
# ============================================================

def route_intent(state: ChatState):

    intent = state["intent"]

    if intent is None:
        return "unknown"

    return intent.intent.lower()




def build_checkout_response(
    cart_id: int,
    customer_id: str,
    pending: dict
):

    validation = validate_payment_eligibility(
        cart_id=cart_id,
        customer_id=customer_id
    )

    cart = get_cart(cart_id)

    if (
        not cart
        or cart["customer_id"] != customer_id
        or cart["status"] != "ACTIVE"
        or not cart["items"]
    ):
        return {
            "pending_order": None,
            "response": (
                "Your active cart could not be found. "
                "Please check your cart and try again."
            )
        }

    if validation["payment_decision"] == "PAYMENT_ALLOWED":

        lines = ["Here is your cart summary:\n"]

        for item in cart["items"]:

            lines.append(
                f"- {item['product_name']}\n"
                f"  Quantity: {item['quantity']} × "
                f"₹{item['price']:.2f}\n"
                f"  Subtotal: ₹{item['subtotal']:.2f}"
            )

        lines.append(
            f"\nCart total: ₹{cart['total_amount']:.2f}"
        )

        if validation.get("pending_prescription_review"):

            lines.append(
                "\nYour prescription has been submitted "
                "and is awaiting pharmacist approval."
            )

            lines.append(
                "You may proceed with payment, but your "
                "medicines will only be dispatched after "
                "the required approval."
            )

        lines.append(
            "\nWould you like to proceed with secure "
            "payment? (yes/no)"
        )

        return {
            "pending_order": {
                **pending,
                "stage": "CHECKOUT_VALIDATED",
                "cart_id": cart_id,
                "checkout_snapshot": get_checkout_snapshot(cart)
            },
            "response": "\n".join(lines)
        }

    issues = []

    for item in validation.get("items", []):

        name = item["product_name"]

        inventory = item["inventory_status"]

        policy = item["prescription_status"]

        verification = item[
            "prescription_verification_status"
        ]

        if inventory != "AVAILABLE":

            issues.append(
                f"- {name}: The requested quantity "
                "is currently unavailable."
            )

        elif policy == "UNKNOWN":

            issues.append(
                f"- {name}: The pharmacy needs to "
                "verify its prescription requirements."
            )

        elif policy == "TRUE":

            messages = {
                "MISSING": "Please upload a prescription.",
                "REJECTED": "Please provide a valid replacement prescription.",
                "EXPIRED": "Your prescription has expired.",
                "INSUFFICIENT_QUANTITY": (
                    "Your prescription does not cover "
                    "the requested quantity."
                )
            }

            if verification in messages:

                issues.append(
                    f"- {name}: {messages[verification]}"
                )

    if not issues:

        issues.append(
            "- Additional pharmacy verification is required."
        )

    return {
        "pending_order": {
            **pending,
            "stage": "CHECKOUT_ON_HOLD",
            "cart_id": cart_id
        },
        "response": (
            "Before we proceed to payment, "
            "please resolve the following:\n\n"
            + "\n".join(issues)
            + "\n\nYour medicines will remain in your cart. "
            "Once resolved, select Retry Checkout."
        )
    }


def advance_catalogue_batch(remaining, confirmed, unavailable):
    confirmed = list(confirmed)
    while remaining:
        choice, *remaining = remaining
        candidates = choice["candidates"]
        if len(candidates) == 1 and candidates[0]["match_method"] != "FUZZY":
            product = candidates[0]
            confirmed.append({
                "product_id": product["product_id"], "product_name": product["product_name"],
                "quantity": choice["quantity"], "action_id": str(uuid4()),
            })
        else:
            return {
                "pending_order": {
                    **choice, "stage": "SELECT_PRODUCT",
                    "remaining_batch": remaining, "confirmed_batch": confirmed,
                    "unavailable_batch": unavailable,
                },
                "response": build_clarification_response(choice["medicine"], candidates, group_strengths=False),
            }
    return {
        "pending_order": {
            "stage": "CONFIRM_VOICE_ORDER", "medicine": confirmed[0]["product_name"],
            "quantity": confirmed[0]["quantity"], "items": confirmed,
        },
        "response": "Please confirm this cart update.\n\n"
        + "\n".join(f"- {item['product_name']}: {item['quantity']}" for item in confirmed)
        + ("\n\nUnavailable from this request:\n" + "\n".join(unavailable) if unavailable else "")
        + "\n\nReply yes to add these medicines or no to cancel.",
    }


def option_number(text):
    ordinal_options = {
        "one": 1,
        "first": 1,
        "two": 2,
        "second": 2,
        "three": 3,
        "third": 3,
        "four": 4,
        "fourth": 4,
        "five": 5,
        "fifth": 5,
        "six": 6,
        "sixth": 6,
        "seven": 7,
        "seventh": 7,
        "eight": 8,
        "eighth": 8,
        "nine": 9,
        "ninth": 9,
        "ten": 10,
        "tenth": 10
    }

    option_match = re.fullmatch(
        r"(?:the\s+)?"
        r"(?:option\s+|number\s+)?"
        r"(\d+|one|two|three|four|five|"
        r"six|seven|eight|nine|ten|"
        r"first|second|third|fourth|fifth|"
        r"sixth|seventh|eighth|ninth|tenth)"
        r"(?:\s+(?:one|option|product))?",
        text
    )

    if option_match:
        value = option_match[1]
        return int(value) if value.isdigit() else ordinal_options[value]
    return None


def clarification_handler(
    state: ChatState,
    config: RunnableConfig
):

    pending = state.get("pending_order")

    if not pending:
        return {
            "response": "There is no pending medicine selection."
        }

    message = state["messages"][-1].content.strip()

    medicine = pending["medicine"]
    quantity = pending["quantity"]
    form = pending.get("form", "")
    stage = pending["stage"]
    all_candidates = pending.get("candidates", [])
    page = pending.get("candidate_page", 0)
    candidates = catalogue_product_page(all_candidates, page) if stage == "SELECT_PRODUCT" else all_candidates
    selected_card = None
    quantity_change = re.fullmatch(rf"make it ({NUMBER_PATTERN})[.?!]?", message.casefold())
    if quantity_change and stage in {"SELECT_STRENGTH", "SELECT_PRODUCT", "CONFIRM_PRODUCT"}:
        updated_quantity = parse_quantity(quantity_change[1])
        if stage == "CONFIRM_PRODUCT":
            inventory = check_inventory_by_product_id(pending["product_id"], updated_quantity)
            if inventory["status"] != "AVAILABLE":
                return {"response": "That quantity is unavailable. Please choose another quantity."}
        return {
            "pending_order": {**pending, "quantity": updated_quantity, "action_id": str(uuid4())},
            "response": (f"Quantity updated to {updated_quantity}. "
                         + ("Reply yes to add it to your cart or no to cancel."
                            if stage == "CONFIRM_PRODUCT" else "Please select the product.")),
        }
    if stage in {"SELECT_PRODUCT", "SELECT_STRENGTH"}:
        normalized = message.casefold().rstrip(".!?")
        if normalized in {"cancel", "cancel that", "no", "nothing else"}:
            return {"pending_order": None, "response": "Medicine selection cancelled."}
        numbered_add = re.fullmatch(rf"add ({NUMBER_PATTERN}) of (.+)", normalized)
        if numbered_add and option_number(numbered_add[2]) is not None:
            quantity = parse_quantity(numbered_add[1])
            pending = {**pending, "quantity": quantity}
            message = normalized = numbered_add[2]

        available_only = normalized in {"show only available products", "show available products", "show in-stock products"}
        cheaper_options = normalized in {"show me cheaper options", "show cheaper options", "show cheaper products"}
        product_filter = re.fullmatch(r"show me (?:the )?(\d+(?:\.\d+)?\s*(?:mg|mcg|g|ml|iu))\s+(\w+)", normalized)
        if available_only or cheaper_options or product_filter:
            if available_only:
                filtered = [row for row in all_candidates if (row.get("stock_quantity") or 0) > 0]
            elif cheaper_options:
                filtered = sorted((row for row in all_candidates if row.get("price_inr") is not None),
                                  key=lambda row: row["price_inr"])
            else:
                strength = extract_strength(product_filter[1])
                form = product_filter[2]
                filtered = [
                    row for row in all_candidates
                    if extract_strength(row.get("strength") or row["product_name"]) == strength
                    and re.search(r"\b" + re.escape(form) + r"s?\b", (row.get("dosage_form") or row["product_name"]).casefold())
                ]
            if not filtered:
                return {"response": "None of the current catalogue matches meet that filter. Try another selection."}
            return {
                "pending_order": {**pending, "stage": "SELECT_PRODUCT", "candidate_page": 0, "candidates": filtered},
                "response": build_clarification_response(medicine, filtered, group_strengths=False),
            }

        selection = re.fullmatch(r"select-catalogue-product (\d+) ([0-9.]+)", message)
        if selection:
            if selection[2] == str(pending.get("confirmation_created_at")):
                selected_card = next((row for row in candidates if str(row["product_id"]) == selection[1]), None)
            if not selected_card:
                return {"response": "That selection has expired. Please use the latest catalogue options."}
        elif normalized in {"show me other options", "show options", "show me the options"} and candidates:
            next_page = catalogue_product_page(all_candidates, page + 1)
            if normalized == "show me other options" and next_page:
                return {
                    "pending_order": {**pending, "stage": "SELECT_PRODUCT", "candidate_page": page + 1},
                    "response": build_clarification_response(medicine, next_page, group_strengths=False),
                }
            prefix = "There are no further matches.\n\n" if normalized == "show me other options" else ""
            return {"response": prefix + build_clarification_response(
                medicine, candidates, group_strengths=stage == "SELECT_STRENGTH"
            )}
        elif stage == "SELECT_PRODUCT" and len(candidates) == 1 and normalized in {"yes", "yes please"}:
            selected_card = candidates[0]
        elif stage == "SELECT_STRENGTH" and (ordinal := option_number(normalized)) is not None:
            strengths = pending.get("strengths", [])
            if 1 <= ordinal <= len(strengths):
                matching = [row for row in candidates if extract_strength(row["product_name"]) == strengths[ordinal - 1]]
                if len(matching) == 1:
                    selected_card = matching[0]
                elif matching:
                    return {
                        "pending_order": {**pending, "stage": "SELECT_PRODUCT", "candidates": matching},
                        "response": build_clarification_response(medicine, matching, group_strengths=False),
                    }
        elif normalized in {"cheaper one", "the cheaper one", "cheapest", "the cheapest one"}:
            priced = sorted((row for row in candidates if row.get("price_inr") is not None), key=lambda row: row["price_inr"])
            if priced and (len(priced) == 1 or priced[0]["price_inr"] < priced[1]["price_inr"]):
                selected_card = priced[0]
        else:
            form_match = re.fullmatch(r"(?:the )?(tablet|capsule|syrup|suspension|drops|cream|ointment)(?:,? not the .+)?", normalized)
            strength = extract_strength(message) if stage == "SELECT_PRODUCT" else None
            if form_match or strength:
                narrowed = [
                    row for row in candidates
                    if (not form_match or re.search(r"\b" + form_match[1] + r"s?\b", (row.get("dosage_form") or row["product_name"]).casefold()))
                    and (not strength or extract_strength(row.get("strength") or row["product_name"]) == strength)
                ]
                if len(narrowed) == 1:
                    selected_card = narrowed[0]
        if selected_card:
            stage = "SELECT_PRODUCT"



        # ============================================================
    # STAGE 0: SELECT QUANTITY
    # ============================================================

    if stage == "SELECT_QUANTITY":

        answer = message.casefold().strip()
        answer = answer.rstrip(".?!।॥").strip()

        if answer in {
            "no", "cancel", "cancel that", "stop",
            "never mind", "no thanks"
        }:

            return {
                "pending_order": None,
                "response": (
                    "Medicine request cancelled. "
                    "Nothing has been added to your cart."
                )
            }

        quantity_match = re.fullmatch(
            r"(?:please\s+)?"
            r"(?:actually,?\s+)?"
            r"(?:i\s+(?:need|want|would\s+like)\s+"
            r"|make\s+it\s+)?"
            rf"({NUMBER_PATTERN})"
            r"(?:\s+(?:units?|tablets?|capsules?))?"
            r"(?:\s+please)?",
            answer
        )

        if quantity_match is None:

            return {
                "response": (
                    f"Please enter a valid positive quantity "
                    f"for {medicine}, or type cancel."
                )
            }

        selected_quantity = parse_quantity(
            quantity_match.group(1)
        )

        if pending.get("selected_catalogue_product"):
            inventory = check_inventory_by_product_id(pending["product_id"], selected_quantity)
            if inventory["status"] != "AVAILABLE" or inventory["product_name"] != pending["product_name"]:
                return {"response": "That selection or quantity is unavailable. Enter another quantity or cancel."}
            return clarification_handler({
                **state, "messages": [HumanMessage(content="yes")],
                "pending_order": {**pending, "quantity": selected_quantity, "stage": "CONFIRM_PRODUCT"},
            }, config)

        query = " ".join(
            part for part in [
                medicine,
                pending.get("strength"),
                form
            ]
            if part
        )

        inventory = check_inventory(
            medicine_name=query,
            quantity=selected_quantity
        )

        if pending.get("reorder_product_id") is not None:

            if (
                inventory.get("status") != "AVAILABLE"
                or inventory.get("product_id")
                    != pending["reorder_product_id"]
                or inventory.get("product_name")
                    != pending.get("product_name")
            ):

                return {
                    "response": (
                        "The exact previously purchased product "
                        "could not be verified for this quantity. "
                        "Please try another quantity or type cancel. "
                        "No substitute has been added."
                    )
                }

        updated_pending = {
            **pending,
            "quantity": selected_quantity
        }

        if inventory["status"] == "AMBIGUOUS":

            candidates = inventory["candidates"]

            strengths = sorted({
                strength
                for candidate in candidates
                if (
                    strength := extract_strength(
                        candidate["product_name"]
                    )
                )
            })

            return {
                "pending_order": {
                    **updated_pending,
                    "stage": (
                        "SELECT_STRENGTH"
                        if len(strengths) > 1
                        else "SELECT_PRODUCT"
                    ),
                    "strengths": strengths,
                    "candidates": candidates,
                    "product_id": None
                },
                "response": build_clarification_response(
                    query,
                    candidates
                )
            }

        if inventory["status"] == "AVAILABLE":

            return {
                "pending_order": {
                    **updated_pending,
                    "stage": "CONFIRM_PRODUCT",
                    "product_id": inventory["product_id"],
                    "product_name": inventory["product_name"],
                    "action_id": str(uuid4())
                },
                "response": (
                    f"I found {inventory['product_name']}.\n\n"
                    f"Quantity: {selected_quantity}\n\n"
                    "Would you like to add this product "
                    "to your cart? (yes/no)"
                )
            }

        if inventory["status"] == "INSUFFICIENT_STOCK":

            return {
                "response": (
                    f"Only {inventory['available_quantity']} "
                    "units are available. "
                    "Please enter another quantity or cancel."
                )
            }

        if inventory["status"] == "NOT_FOUND":

            brand_response = build_unavailable_brand_response(
                medicine
            )

            return {
                "pending_order": None,
                "response": (
                    brand_response
                    or (
                        f"I couldn't find {query} "
                        "in the catalogue. "
                        "Please check the medicine name."
                    )
                )
            }

        return {
            "response": (
                "Inventory could not be verified. "
                "Please retry or type cancel."
            )
        }

    if stage == "CONFIRM_VOICE_ORDER":

        answer = re.sub(
            r"\s+",
            " ",
            message.casefold()
        ).strip().rstrip(".?!।॥").strip()

        negative_tokens = re.findall(
            r"\w+",
            answer
        )

        repeated_negative = (
            bool(negative_tokens)
            and all(
                token in {"no", "nope"}
                for token in negative_tokens
            )
        )

        if answer in {
            "no", "n", "nope",
            "cancel", "stop",
            "cancel order",
            "cancel request",
            "cancel pending order",
            "cancel purchase",
            "no thanks",
            "no thank you",
            "never mind",
            "nevermind"
        } or repeated_negative:

            return {
                "pending_order": None,
                "response": (
                    "Pending medicine request cancelled. "
                    "Please check your cart before "
                    "submitting another request."
                )
            }

        replacement_order = extract_explicit_order(
            message
        )

        if (
            replacement_order is not None
            and not replacement_order.needs_clarification
            and replacement_order.items
        ):

            return {
                "pending_order": None,
                "response": (
                    "Your previous pending request "
                    "has been cancelled.\n\n"
                    "Please repeat your new medicine "
                    "request so I can verify it."
                )
            }

        if answer not in {
            "yes", "y", "confirm", "yes confirm"
        }:

            lines = ["Your pending medicine request:\n"]

            for item in pending.get("items", []):

                lines.append(
                    f"- {item['product_name']}: "
                    f"{item['quantity']}"
                )

            lines.append(
                "\nReply yes to confirm or no to cancel."
            )

            return {
                "response": "\n".join(lines)
            }

        customer_id = config["configurable"].get(
            "customer_id"
        )

        if not customer_id:

            return {
                "response": "Please log in again."
            }

        items = pending.get("items", [])

        if not items:

            return {
                "pending_order": None,
                "response": (
                    "This confirmation has expired. "
                    "Please repeat your medicine request."
                )
            }

        try:

            result = add_agent_selected_products(
                customer_id=customer_id,
                items=items
            )

        except ValueError as error:

            return {
                "pending_order": None,
                "response": (
                    f"The medicine request could not be completed.\n"
                    f"{error}\n\n"
                    "Please review your cart and revise "
                    "your medicine request."
                )
            }

        except Exception:

            return {
                "response": (
                    "The cart update could not be verified. "
                    "Reply yes to retry the same request safely."
                )
            }

        cart_id = result["cart_id"]

        if result["already_processed"]:

            lines = [
                "This medicine request was already processed.",
                "No duplicate medicines have been added.",
                "Please check your current cart."
            ]

        else:

            lines = [
                "All confirmed medicines have been "
                "added successfully:\n"
            ]

            for item in items:

                lines.append(
                    f"- {item['product_name']}: "
                    f"{item['quantity']}"
                )

        from app.agents.cart_agent import cart_agent
        lines.append(cart_agent.summarize(get_cart(cart_id)))
        lines.append("\nWould you like anything else?")

        next_pending = {
            "stage": "ADDED_TO_CART",
            "medicine": items[0]["product_name"],
            "quantity": items[0]["quantity"],
            "cart_id": cart_id
        }

        if len(items) == 1:

            next_pending["product_id"] = items[0]["product_id"]

        return {
            "pending_order": next_pending,
            "response": "\n".join(lines)
        }
    # ============================================================
    # STAGE 1: SELECT MEDICINE STRENGTH
    # ============================================================

    if stage == "SELECT_STRENGTH":


        if pending.get("missing_strength"):

            answer = message.casefold().strip()
            answer = answer.rstrip(".!।॥").strip()

            if answer in {
                "no", "cancel", "stop",
                "never mind", "no thanks"
            }:

                return {
                    "pending_order": None,
                    "response": (
                        "Medicine request cancelled. "
                        "Nothing from this request was added."
                    )
                }

            strength_match = re.fullmatch(
                r"(?P<strength>[0-9]+(?:\.[0-9]+)?"
                r"\s*(?:mcg|mg|ml|g))"
                r"(?:\s*,?\s+"
                rf"(?P<quantity>{NUMBER_PATTERN})"
                r"(?:\s+(?:units?|tablets?|capsules?))?"
                r")?",
                answer
            )

            if strength_match is None:

                return {
                    "response": (
                        f"Please specify the strength of {medicine}, "
                        "such as 100 mg, or type cancel."
                    )
                }

            selected_strength = re.sub(
                r"(?<=\d)\s*(?=[a-z])",
                " ",
                strength_match.group("strength")
            )

            if strength_match.group("quantity"):

                quantity = parse_quantity(
                    strength_match.group("quantity")
                )

            query = " ".join(
                part for part in [
                    medicine,
                    selected_strength,
                    form
                ]
                if part
            )

            inventory = check_inventory(
                medicine_name=query,
                quantity=quantity
            )

            if (
                inventory.get("status") != "AVAILABLE"
                or inventory.get("match_method") not in {
                    "EXACT", "NORMALIZED"
                }
                or not inventory.get("product_id")
                or not inventory.get("product_name")
            ):

                return {
                    "response": (
                        f"I couldn't verify {query} "
                        f"for {quantity} units. "
                        "Please check the strength or quantity, "
                        "or type cancel. No substitute has been added."
                    )
                }

            return {
                "pending_order": {
                    **pending,
                    "missing_strength": False,
                    "stage": "CONFIRM_PRODUCT",
                    "strength": selected_strength,
                    "quantity": quantity,
                    "product_id": inventory["product_id"],
                    "product_name": inventory["product_name"],
                    "action_id": str(uuid4())
                },
                "response": (
                    f"I found {inventory['product_name']}.\n\n"
                    f"Quantity: {quantity}\n\n"
                    "Would you like to add this product "
                    "to your cart? (yes/no)"
                )
            }

        selected_strength = extract_strength(message)

        if not selected_strength:
            return {
                "response": (
                    "Please select a strength, such as 500 mg."
                )
            }

        allowed_strengths = pending.get("strengths", [])

        if selected_strength not in allowed_strengths:
            return {
                "response": (
                    "Please choose one of the available strengths: "
                    f"{', '.join(allowed_strengths)}."
                )
            }

        query = " ".join(
            part
            for part in [
                medicine,
                selected_strength,
                form
            ]
            if part
        )

        inventory = check_inventory(
            medicine_name=query,
            quantity=quantity
        )

        # Multiple products found for selected strength
        if inventory["status"] == "AMBIGUOUS":

            return {
                "pending_order": {
                    **pending,
                    "strength": selected_strength,
                    "stage": "SELECT_PRODUCT",
                    "candidates": inventory["candidates"]
                },
                "response": build_clarification_response(
                    query,
                    inventory["candidates"]
                )
            }

        # Exactly one matching product
        if inventory["status"] == "AVAILABLE":

            return {
                "pending_order": {
                    **pending,
                    "strength": selected_strength,
                    "product_id": inventory["product_id"],
                    "product_name": inventory["product_name"],
                    "action_id": str(uuid4()),
                    "stage": "CONFIRM_PRODUCT"
                },
                "response": (
                    f"I found {inventory['product_name']}. "
                    f"{quantity} requested. "
                    "Would you like to add this product "
                    "to your cart?"
                )
            }

        if inventory["status"] == "INSUFFICIENT_STOCK":

            return {
                "response": (
                    f"{inventory['product_name']} does not have "
                    f"sufficient stock for {quantity} units. "
                    "Please choose another strength or quantity."
                )
            }

        return {
            "response": (
                "I couldn't resolve that strength. "
                "Please choose one of the listed options."
            )
        }

    # ============================================================
    # STAGE 2: SELECT EXACT PRODUCT
    # ============================================================

    if stage == "SELECT_PRODUCT":

        candidates = pending.get("candidates", [])

        selected = selected_card

        selection_text = re.sub(
            r"\s+",
            " ",
            message.casefold()
        ).strip().rstrip(".?!।॥").strip()

        position = option_number(selection_text)
        if selected is None and position is not None and 1 <= position <= len(candidates):
            selected = candidates[position - 1]

        # Match complete product names while tolerating
        # transcription punctuation and tablet plurals.

        def normalize_selection_name(value):

            value = value.casefold()

            value = re.sub(
                r"[^\w\s]",
                " ",
                value
            )

            value = re.sub(
                r"\btablets\b",
                "tablet",
                value
            )

            return re.sub(
                r"\s+",
                " ",
                value
            ).strip()

        if selected is None:

            normalized_selection = (
                normalize_selection_name(message)
            )

            matching_candidates = [
                candidate
                for candidate in candidates
                if normalize_selection_name(
                    candidate["product_name"]
                ) == normalized_selection
            ]

            if len(matching_candidates) == 1:

                selected = matching_candidates[0]
        # Invalid product selection
        if selected is None:

            options = "\n".join(
                f"{index}. {candidate['product_name']}"
                for index, candidate in enumerate(
                    candidates,
                    start=1
                )
            )

            return {
                "response": (
                    "Please select one of these products:\n\n"
                    f"{options}"
                )
            }

        # Recheck inventory before confirmation
        inventory = check_inventory_by_product_id(selected["product_id"], quantity or 1)

        if (
            inventory["status"] != "AVAILABLE"
            or inventory["product_name"] != selected["product_name"]
        ):

            return {
                "response": (
                    "I couldn't verify sufficient stock "
                    "for that exact product. "
                    "Please choose another product."
                )
            }

        if "remaining_batch" in pending:
            return advance_catalogue_batch(pending["remaining_batch"], [
                *pending["confirmed_batch"],
                {"product_id": selected["product_id"], "product_name": selected["product_name"],
                 "quantity": quantity, "action_id": str(uuid4())},
            ], pending["unavailable_batch"])
        if quantity is None:
            return {
                "pending_order": {
                    **pending, "stage": "SELECT_QUANTITY",
                    "selected_catalogue_product": True, "action_id": str(uuid4()),
                    "product_id": selected["product_id"], "product_name": selected["product_name"],
                },
                "response": f"How many units of {selected['product_name']} would you like?",
            }

        if pending.get("add_on_selection"):
            return clarification_handler({
                **state, "messages": [HumanMessage(content="yes")],
                "pending_order": {
                    **pending, "stage": "CONFIRM_PRODUCT",
                    "product_id": selected["product_id"], "product_name": selected["product_name"],
                },
            }, config)

        # Exact product successfully selected
        return {
            "pending_order": {
                **pending,
                "product_id": selected["product_id"],
                "product_name": selected["product_name"],
                "action_id": str(uuid4()),
                "stage": "CONFIRM_PRODUCT"
            },
            "response": (
                f"You selected {selected['product_name']}.\n\n"
                f"Quantity: {quantity}\n\n"
                "Would you like to add this product "
                "to your cart? (yes/no)"
            )
        }

    # ============================================================
    # STAGE 3: CONFIRM PRODUCT SELECTION
    # ============================================================

    if stage == "CONFIRM_PRODUCT":

        answer = re.sub(
            r"\s+",
            " ",
            message.casefold()
        ).strip().rstrip(".?!।॥").strip()

        # Customer cancels
        if answer in {
            "no",
            "n",
            "cancel",
            "cancel that",
            "nope",
            "no thanks",
            "no thank you"
        }:

            customer_id = config["configurable"].get(
                "customer_id"
            )

            if customer_id:

                carts = get_customer_carts(customer_id)

                active_carts = [
                    cart for cart in carts
                    if cart["status"] == "ACTIVE"
                ]

                if active_carts:

                    cart_id = max(
                        active_carts,
                        key=lambda cart: cart["cart_id"]
                    )["cart_id"]

                    cart = get_cart(cart_id)

                    if (
                        cart
                        and cart["customer_id"] == customer_id
                        and cart["status"] == "ACTIVE"
                        and cart["items"]
                    ):

                        return {
                            "pending_order": {
                                "stage": "ADDED_TO_CART",
                                "medicine": medicine,
                                "quantity": quantity,
                                "cart_id": cart_id
                            },
                            "response": (
                                "Okay, I haven't added this medicine. "
                                "Your existing medicines remain in your cart.\n\n"
                                "Would you like anything else?"
                            )
                        }

            return {
                "pending_order": None,
                "response": (
                    "Okay, I haven't added this medicine. "
                    "Would you like anything else?"
                )
            }

        # Customer confirms
        if answer in {
            "yes",
            "y",
            "confirm",
            "yes please",
            "yes confirm"
        }:

            customer_id = config["configurable"].get("customer_id")

            if not customer_id:
                return {
                    "response": (
                        "Your session could not be verified. "
                        "Please log in again."
                    )
                }

            product_id = pending.get("product_id")
            product_name = pending.get("product_name")
            action_id = pending.get("action_id")

            if not product_id or not product_name or not action_id:
                return {
                    "pending_order": None,
                    "response": (
                        "The selected product could not be verified. "
                        "Please start your selection again."
                    )
                }

            try:
                result = add_agent_selected_product(
                    customer_id=customer_id,
                    product_id=product_id,
                    product_name=product_name,
                    quantity=quantity,
                    action_id=action_id
                )

            except ValueError as e:
                return {
                    "response": (
                        f"I couldn't add the medicine to your cart: {e}"
                    )
                }

            except Exception:
                return {
                    "response": (
                        "Something went wrong while updating your cart. "
                        "Please try again."
                    )
                }

            # Database insertion succeeded.
            return {
                "pending_order": {
                    **pending,
                    "stage": "ADDED_TO_CART",
                    "cart_id": result["cart_id"]
                },
                "response": (
                    f"{quantity} of {product_name} "
                    f"{'was already processed' if result['already_processed'] else 'has been added'} "
                    f"to your cart successfully.\n\n"
                    "Would you like anything else?"
                )
            }

        return {
            "response": (
                "Please reply 'yes' to confirm "
                "or 'no' to cancel."
            )
        }

        # ============================================================
    # STAGE 4: AFTER ADDING MEDICINE TO CART
    # ============================================================

    if stage == "ADDED_TO_CART":

        answer = re.sub(r"\s+", " ", message.casefold()).strip().rstrip(".?!।॥").strip()

        if answer in {
    "no",
    "n",
    "nope",
    "nothing else",
    "no thanks",
    "no thank you",
    "no, thanks",
    "no, thank you",
    "no nothing else",
    "no, nothing else",
    "i don't need anything else",
    "no i don't need anything else",
    "no, i don't need anything else",
    "i do not need anything else",
    "that's all",
    "thats all",
    "that is all",
    "nothing more",
    "no more",
    "no more medicines",
    "i am done"
}:
            return {
                "pending_order": {
                    **pending,
                    "stage": "ASK_CHECKOUT"
                },
                "response": (
                    "Your medicines are in your cart. "
                    "Would you like to proceed to checkout? (yes/no)"
                )
            }

        if answer in {
            "yes",
            "y",
            "sure",
            "yes please",
            "i need another medicine"
        }:
            return {
                "pending_order": None,
                "response": (
                    "Sure! Please tell me which medicine "
                    "you would like to add."
                )
            }

        new_order = extract_explicit_order(message)

        if new_order is None:

            new_order = extract_simple_medicine_order(
                message
            )

        if new_order is not None:

            updated_state = {
                **state,
                "pending_order": None,
                "intent": UserIntent(intent="ORDER")
            }

            result = order_handler(
                updated_state,
                config
            )

            return {
                "pending_order": None,
                "intent": updated_state["intent"],
                **result
            }

        return {
            "response": (
                "Please specify the additional medicine "
                "with its quantity, or say 'no' "
                "to proceed to checkout."
            )
        }

    # ============================================================
    # STAGE 5: ASK WHETHER TO PROCEED TO CHECKOUT
    # ============================================================

    if stage == "ASK_CHECKOUT":

        answer = re.sub(r"\s+", " ", message.casefold()).strip().rstrip(".?!।॥").strip()

        if answer in {
    "yes",
    "y",
    "confirm",
    "proceed",
    "yes please",
    "yes, please",
    "sure",
    "go ahead",
    "yes proceed",
    "yes, proceed",
    "proceed to checkout",
    "yes proceed to checkout",
    "yes, proceed to checkout",
    "let's checkout",
    "checkout"
}:

            customer_id = config["configurable"].get(
                "customer_id"
            )

            if not customer_id:

                return {
                    "response": "Please log in again."
                }

            carts = get_customer_carts(customer_id)

            active_carts = [
                cart for cart in carts
                if cart["status"] == "ACTIVE"
            ]

            if not active_carts:

                return {
                    "pending_order": None,
                    "response": "Your cart is empty."
                }

            cart_id = max(
                active_carts,
                key=lambda cart: cart["cart_id"]
            )["cart_id"]

            return build_checkout_response(
                cart_id=cart_id,
                customer_id=customer_id,
                pending=pending
            )

        if answer in {
            "no", "n", "cancel", "later",
            "nope", "no thanks", "no thank you"
        }:

            return {
                "pending_order": None,
                "response": (
                    "No problem. Your medicines will "
                    "remain in your cart."
                )
            }

        return {
            "response": (
                "Would you like to proceed to "
                "checkout? (yes/no)"
            )
        }
    # ============================================================
    # FALLBACK
    # ============================================================

        # ============================================================
    # STAGE 6: PAYMENT CONFIRMATION
    # ============================================================

    if stage == "CHECKOUT_VALIDATED":

        answer = re.sub(r"\s+", " ", message.casefold()).strip().rstrip(".?!।॥").strip()

        if answer in {
            "no", "n", "cancel", "not now", "later"
        }:

            return {
                "pending_order": None,
                "response": (
                    "Payment has not been initiated. "
                    "Your medicines remain in your cart."
                )
            }

        customer_id = config["configurable"].get(
            "customer_id"
        )

        cart_id = pending.get("cart_id")

        if not customer_id or not cart_id:

            return {
                "pending_order": None,
                "response": (
                    "Your checkout session could not "
                    "be verified."
                )
            }

        if answer in {
            "retry", "recheck", "recheck checkout",
            "check again"
        }:

            return build_checkout_response(
                cart_id,
                customer_id,
                pending
            )

        if answer not in {
            "yes",
            "y",
            "confirm",
            "proceed",
            "yes proceed",
            "yes, proceed",
            "proceed with payment",
            "yes proceed with payment",
            "yes, proceed with payment",
            "confirm payment",
            "yes confirm payment",
            "yes, confirm payment",
            "yes, please proceed with payment",
            "yes please proceed with payment",
            "yes, pay now",
            "pay now"
        }:

            return {
                "response": (
                    "Would you like to proceed with "
                    "secure payment? (yes/no)"
                )
            }



        current_cart = get_cart(cart_id)

        if (
            not current_cart
            or current_cart["customer_id"] != customer_id
            or current_cart["status"] != "ACTIVE"
            or not current_cart["items"]
        ):

            return {
                "pending_order": None,
                "response": (
                    "Your active cart is empty or unavailable. "
                    "Please check your cart again."
                )
            }

        current_snapshot = get_checkout_snapshot(
            current_cart
        )

        if (
            pending.get("checkout_snapshot")
            != current_snapshot
        ):

            updated_checkout = build_checkout_response(
                cart_id=cart_id,
                customer_id=customer_id,
                pending=pending
            )

            updated_checkout["response"] = (
                "Your cart has changed since your "
                "previous checkout confirmation.\n\n"
                + updated_checkout["response"]
            )

            return updated_checkout

        validation = validate_payment_eligibility(
            cart_id=cart_id,
            customer_id=customer_id
        )

        if validation["payment_decision"] != "PAYMENT_ALLOWED":

            return build_checkout_response(
                cart_id,
                customer_id,
                pending
            )

        return {
            "pending_order": {
                **pending,
                "stage": "PAYMENT_READY"
            },
            "response": (
                "Your cart is ready for payment.\n\n"
                "Select Continue to Secure Checkout "
                "to choose a saved or new delivery address, review your order "
                "and authorize payment."
            )
        }
    # ============================================================
    # STAGE 7: CHECKOUT ON HOLD
    # ============================================================

    if stage == "CHECKOUT_ON_HOLD":

        answer = re.sub(r"\s+", " ", message.casefold()).strip().rstrip(".?!।॥").strip()

        if answer in {
            "cancel",
            "no",
            "n",
            "later",
            "checkout later",
            "continue shopping",
            "keep shopping",
            "not now",
            "maybe later",
            "cancel checkout"
        }:

            return {
                "pending_order": None,
                "response": (
                    "Checkout has been paused. "
                    "Your medicines remain in your cart."
                )
            }

        if answer not in {
            "retry",
            "check again",
            "recheck",
            "recheck checkout",
            "prescription uploaded",
            "yes",
            "retry checkout",
            "try again",
            "check again please",
            "y"
        }:

            return {
                "response": (
                    "Your cart is awaiting verification.\n\n"
                    "You can retry checkout after resolving the "
                    "outstanding requirements, or say "
                    "'continue shopping' to add more medicines."
                )
            }

        customer_id = config["configurable"].get(
            "customer_id"
        )

        cart_id = pending.get("cart_id")

        if not customer_id or not cart_id:

            return {
                "pending_order": None,
                "response": (
                    "Your checkout session has expired."
                )
            }

        return build_checkout_response(
            cart_id=cart_id,
            customer_id=customer_id,
            pending=pending
        )
# ============================================================
# BUILD GRAPH
# ============================================================
def route_start(state: ChatState):

    pending = state.get("pending_order")

    if pending:
        stage = pending.get("stage")

        if stage in {
            "SELECT_QUANTITY",
            "SELECT_STRENGTH",
            "SELECT_PRODUCT",
            "CONFIRM_PRODUCT",
            "CONFIRM_VOICE_ORDER",
            "ADDED_TO_CART",
            "ASK_CHECKOUT",
            "CHECKOUT_VALIDATED",
            "CHECKOUT_ON_HOLD"
        }:
            return "clarification"

    return "classify"


graph_builder = StateGraph(ChatState)


# Add nodes

graph_builder.add_node(
    "classify_intent",
    classify_intent
)

graph_builder.add_node(
    "order_handler",
    order_handler
)

graph_builder.add_node(
    "medicine_advice_handler",
    medicine_advice_handler
)

graph_builder.add_node(
    "refill_handler",
    refill_handler
)

graph_builder.add_node(
    "order_status_handler",
    order_status_handler
)

graph_builder.add_node(
    "general_handler",
    general_handler
)

graph_builder.add_node(
    "unknown_handler",
    unknown_handler
)


# ============================================================
# START → INTENT CLASSIFIER
# ============================================================

graph_builder.add_node(
    "clarification_handler",
    clarification_handler
)

graph_builder.add_conditional_edges(
    START,
    route_start,
    {
        "classify": "classify_intent",
        "clarification": "clarification_handler"
    }
)

graph_builder.add_edge(
    "clarification_handler",
    END
)


# ============================================================
# CONDITIONAL ROUTING
# ============================================================

graph_builder.add_conditional_edges(
    "classify_intent",

    route_intent,
    {
        "order": "order_handler",
        "medicine_advice": "medicine_advice_handler",
        "refill": "refill_handler",
        "order_status": "order_status_handler",
        "general": "general_handler",
        "unknown": "unknown_handler"
    }
)


# ============================================================
# END NODES
# ============================================================

graph_builder.add_edge(
    "order_handler",
    END
)

graph_builder.add_edge(
    "medicine_advice_handler",
    END
)

graph_builder.add_edge(
    "refill_handler",
    END
)

graph_builder.add_edge(
    "order_status_handler",
    END
)

graph_builder.add_edge(
    "general_handler",
    END
)

graph_builder.add_edge(
    "unknown_handler",
    END
)


# ============================================================
# COMPILE
# ============================================================
CHAT_DATABASE_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "chat_memory.db"
)

CHAT_DATABASE_PATH.parent.mkdir(
    parents=True,
    exist_ok=True
)

chat_memory_connection = sqlite3.connect(
    str(CHAT_DATABASE_PATH),
    check_same_thread=False,
    timeout=30
)

checkpoint_serializer = JsonPlusSerializer(
    allowed_msgpack_modules=[
        ("app.schemas.intent", "UserIntent"),

        ("app.schemas.order", "OrderExtraction"),
        ("app.schemas.order", "MedicineItem"),

        ("app.schemas.inventory", "InventoryBatchResult"),
        ("app.schemas.inventory", "InventoryResult"),
        ("app.schemas.inventory", "InventoryCandidate"),

        ("app.schemas.order_validation", "OrderValidationResult"),
        ("app.schemas.order_validation", "OrderItemValidation"),
    ]
)

memory = SqliteSaver(
    chat_memory_connection,
    serde=checkpoint_serializer
)

memory.setup()

chat_execution_lock = threading.RLock()


def reset_chat_thread(customer_id: str, conversation_id: str) -> None:
    with chat_execution_lock:
        memory.delete_thread(f"{customer_id}:{conversation_id}")

chat_graph = graph_builder.compile(
    checkpointer=memory
)

# ============================================================
# PUBLIC FUNCTION
# ============================================================
def run_chat_agent(
    user_message: str,
    conversation_id: str,
    customer_id: str,
    source: str = "text"
):

    if not customer_id or not conversation_id:

        raise ValueError(
            "Customer and conversation are required."
        )

    config = {
        "configurable": {
            "thread_id": (
                f"{customer_id}:{conversation_id}"
            ),
            "customer_id": customer_id,
            "source": source
        }
    }

    state_update = {
        "messages": [
            HumanMessage(content=user_message)
        ],
        "intent": None,
        "extracted_order": None,
        "inventory_result": None,
        "order_validation": None,
        "response": ""
    }

    with chat_execution_lock:

        previous_state = chat_graph.get_state(
            config
        ).values

        previous_pending = previous_state.get(
            "pending_order"
        )

        started = perf_counter()

        result = chat_graph.invoke(
            state_update,
            config=config
        )

        current_pending = result.get(
            "pending_order"
        )

        stamped_pending = stamp_confirmation(
            current_pending,
            previous_pending
        )

        if stamped_pending != current_pending:

            chat_graph.update_state(
                config,
                {
                    "pending_order": stamped_pending
                }
            )

            result = chat_graph.get_state(
                config
            ).values

        elapsed = perf_counter() - started

        print(
            f"[PERFORMANCE] Chat graph: "
            f"{elapsed:.2f} seconds"
        )

        response_text = result.get("response", "")

        if response_text:

            chat_graph.update_state(
                config,
                {
                    "messages": [
                        AIMessage(
                            content=response_text
                        )
                    ]
                }
            )

            result = chat_graph.get_state(
                config
            ).values

        return result
