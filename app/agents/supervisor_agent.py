from app.agents.chat_agent import (
    run_chat_agent,
    chat_graph,
    chat_execution_lock
)

from app.services.cart_service import (
    get_cart,
    get_customer_carts,
    clear_cart,
    get_cart_snapshot
)

from app.services.checkout_validation_service import(
    validate_payment_eligibility
)

from app.agents.cart_agent import cart_agent
from app.services.medicine_clarification_service import catalogue_product_page

from langchain_core.messages import (
    HumanMessage,
    AIMessage
)
import re
from time import perf_counter

from app.services.language_service import(
    normalize_multilingual_command
)

import httpx
import logging

from ollama import ResponseError

from app.agents.order_tracking_agent import OrderTrackingAgent

from app.services.confirmation_service import (
    confirmation_expired,
    stamp_confirmation
)

from app.services.order_extraction_service import (
    extract_explicit_order,
    extract_simple_medicine_order
)

from contextlib import closing

from app.database.db import get_connection

from app.agents.intelligence_agent import intelligence_agent

from app.services.reorder_workflow_service import (
    process_reorder_request
)

from app.services.agent_monitor import monitor_agent





logger = logging.getLogger(__name__)


class SupervisorAgent:

    def get_active_cart(self, customer_id):

        carts = get_customer_carts(customer_id)

        active_carts = [
            cart
            for cart in carts
            if cart["status"] == "ACTIVE"
        ]

        if not active_carts:
            return None

        latest_cart = max(
            active_carts,
            key=lambda cart: cart["cart_id"]
        )

        return get_cart(latest_cart["cart_id"])


    def get_chat_history(self, customer_id, conversation_id):

        config = {
            "configurable": {
                "thread_id": (
                    f"{customer_id}:{conversation_id}"
                ),
                "customer_id": customer_id
            }
        }

        with chat_execution_lock:

            state = chat_graph.get_state(config).values

            history = []

            for message in state.get("messages", [])[-100:]:

                if isinstance(message, HumanMessage):
                    role = "user"

                elif isinstance(message, AIMessage):
                    role = "bot"

                else:
                    continue

                if not isinstance(message.content, str):
                    continue

                if not message.content.strip():
                    continue

                history.append({
                    "role": role,
                    "content": message.content
                })

            pending = state.get("pending_order") or {}

            return {
                "messages": history,
                "stage": pending.get("stage")
            }



    def resume_payment(
        self,
        customer_id,
        conversation_id,
        order_id
    ):

        if not customer_id or not conversation_id:
            raise ValueError("Authentication required.")

        if type(order_id) is not int or order_id <= 0:
            raise ValueError("Invalid order ID.")

        config = {
            "configurable": {
                "thread_id": (
                    f"{customer_id}:{conversation_id}"
                ),
                "customer_id": customer_id
            }
        }

        with chat_execution_lock:

            response_text = (
                OrderTrackingAgent().confirm_payment(
                    customer_id=customer_id,
                    order_id=order_id
                )
            )

            with closing(get_connection()) as conn:

                order = conn.execute("""
                    SELECT cart_id
                    FROM orders
                    WHERE order_id = ?
                      AND customer_id = ?
                """, (
                    order_id,
                    customer_id
                )).fetchone()

            if order is None:
                raise ValueError("Order not found.")

            state = chat_graph.get_state(config).values

            pending = state.get("pending_order") or {}

            message_id = f"payment-confirmed-{order_id}"

            already_recorded = any(
                isinstance(message, AIMessage)
                and message.id == message_id
                for message in state.get("messages", [])
            )

            state_update = {}

            if (
                pending.get("stage") == "PAYMENT_READY"
                and pending.get("cart_id") == order["cart_id"]
            ):

                state_update.update({
                    "pending_order": None,
                    "intent": None,
                    "extracted_order": None,
                    "inventory_result": None,
                    "order_validation": None
                })

            if not already_recorded:

                state_update.update({
                    "messages": [
                        AIMessage(
                            content=response_text,
                            id=message_id
                        )
                    ],
                    "response": response_text
                })

            if state_update:

                chat_graph.update_state(
                    config,
                    state_update
                )

            return {
                "response": response_text,
                "order_id": order_id,
                "already_recorded": already_recorded
            }


    @monitor_agent(
        "SupervisorAgent",
        "PROCESS_MESSAGE"
    )
    def process_message(
        self,
        message,
        customer_id,
        conversation_id,
        source="text"
    ):

        message = message.strip()

        if source not in ("text", "voice"):
            raise ValueError("Invalid chat source.")

        if not customer_id:
            raise ValueError("Authentication required.")

        if not message:
            raise ValueError("Message cannot be empty.")

        if len(message) > 4000:
            raise ValueError("Message is too long.")

        config = {
            "configurable": {
                "thread_id": (
                    f"{customer_id}:{conversation_id}"
                ),
                "customer_id": customer_id
            }
        }

        with chat_execution_lock:

            previous_state = (
                chat_graph.get_state(config).values
            )

            previous_pending = (
                previous_state.get("pending_order") or {}
            )

            previous_stage = previous_pending.get("stage")

                        # ============================================
            # PENDING CONFIRMATION EXPIRY
            # ============================================

            if confirmation_expired(previous_pending):

                response_text = (
                    "Your previous confirmation has expired.\n\n"
                    "Please check your cart and repeat "
                    "your request before continuing."
                )

                chat_graph.update_state(
                    config,
                    {
                        "messages": [
                            HumanMessage(content=message),
                            AIMessage(content=response_text)
                        ],
                        "pending_order": None,
                        "reorder_snapshot": None,
                        "intent": None,
                        "extracted_order": None,
                        "inventory_result": None,
                        "order_validation": None,
                        "response": response_text
                    }
                )

                return {
                    "response": response_text,
                    "intent": None,
                    "stage": None,
                    "action": None
                }

                        # ============================================
            # SAFE PENDING REQUEST REPLACEMENT
            # ============================================

            if message.startswith("select-catalogue-product ") and previous_stage not in {"SELECT_PRODUCT", "SELECT_STRENGTH"}:
                return {"response": "That selection has expired. Please use the latest catalogue options.",
                        "intent": None, "stage": previous_stage, "action": None}

            if previous_stage in {"DELIVERY_SELECT", "DELIVERY_NEW", "DELIVERY_CONFIRM"}:
                from app.services.conversational_delivery import advance_delivery
                next_pending, response_text, action = advance_delivery(customer_id, previous_pending, message)
                next_pending = stamp_confirmation(next_pending, previous_pending)
                chat_graph.update_state(config, {"messages": [HumanMessage(content=message), AIMessage(content=response_text)], "pending_order": next_pending, "response": response_text, "intent": None})
                return {"response": response_text, "intent": None, "stage": next_pending.get("stage") if next_pending else None, "action": action}

            if previous_stage in {
                "SELECT_QUANTITY",
                "SELECT_STRENGTH",
                "SELECT_PRODUCT",
                "CONFIRM_PRODUCT",
                "CONFIRM_VOICE_ORDER",
                "CONFIRM_VOICE_CART_EDIT",
                "CONFIRM_CLEAR_CART",
                "ASK_CHECKOUT",
                "CHECKOUT_VALIDATED",
                "CHECKOUT_ON_HOLD"
            }:

                replacement = extract_explicit_order(
                    message
                )


                if (
                    replacement is None
                    and previous_stage in {
                        "CHECKOUT_ON_HOLD",
                        "ASK_CHECKOUT",
                        "CHECKOUT_VALIDATED"
                    }
                ):
                    replacement = extract_simple_medicine_order(
                        message
                    )

                if (
                    replacement is not None
                    and not replacement.needs_clarification
                    and replacement.items
                ):

                    response_text = (
                        "Your previous pending conversation "
                        "has been closed.\n\n"
                        "Please repeat your new medicine "
                        "request so I can verify it."
                    )

                    chat_graph.update_state(
                        config,
                        {
                            "messages": [
                                HumanMessage(content=message),
                                AIMessage(content=response_text)
                            ],
                            "pending_order": None,
                            "reorder_snapshot": None,
                            "intent": None,
                            "extracted_order": None,
                            "inventory_result": None,
                            "order_validation": None,
                            "response": response_text
                        }
                    )

                    return {
                        "response": response_text,
                        "intent": None,
                        "stage": None,
                        "action": None
                    }


            message = normalize_multilingual_command(
                message=message,
                stage=previous_stage
            )

            if message == "please specify a catalogue medicine":
                return {
                    "response": "Which medicine would you like? Please give the name and strength if known.",
                    "intent": None, "stage": previous_stage, "action": None,
                }

            normalized_message = re.sub(
                r"\s+",
                " ",
                message.casefold().strip().rstrip(".?!")
            )

            if source == "voice":

                voice_read_only_aliases = {
                    "show my back": "show my cart",
                    "show me my back": "show my cart",
                    "show my basket": "show my cart",
                    "view my basket": "show my cart",
                    "show my shopping cart": "show my cart",
                    "show my card": "show my cart",
                    "show my cards": "show my cart",
                    "showed my card": "show my cart",
                    "showed my cart": "show my cart",
                    "show me my card": "show my cart",
                    "show me my cards": "show my cart",
                    "view my card": "show my cart",
                    "view my cards": "show my cart",
                    "what is in my card": "show my cart",
                    "what's in my card": "show my cart"
                }

                if normalized_message in voice_read_only_aliases:

                    message = voice_read_only_aliases[
                        normalized_message
                    ]

                    normalized_message = message



                        # ============================================
            # DIRECT ORDER TRACKING AGENT
            # ============================================

            tracking_started = perf_counter()


                        # PERSONALIZED REORDER WORKFLOW

            reorder_result = process_reorder_request(
                message=normalized_message,
                customer_id=customer_id,
                previous_state=previous_state,
                previous_pending=previous_pending
            )

            if reorder_result is not None:

                response_text = reorder_result["response"]

                next_pending = reorder_result["pending_order"]

                chat_graph.update_state(
                    config,
                    {
                        "messages": [
                            HumanMessage(content=message),
                            AIMessage(content=response_text)
                        ],

                        "pending_order": next_pending,

                        "reorder_snapshot":
                            reorder_result["reorder_snapshot"],

                        "response": response_text
                    }
                )

                return {
                    "response": response_text,

                    "intent": None,

                    "stage": (
                        next_pending.get("stage")
                        if next_pending else None
                    ),

                    "action": None
                }



            # Invalidate reorder lists after unrelated requests.

            if previous_state.get("reorder_snapshot") is not None:

                chat_graph.update_state(
                    config,
                    {
                        "reorder_snapshot": None
                    }
                )

            # CUSTOMER INTELLIGENCE AGENT

            intelligence_response = intelligence_agent.process(
                message=normalized_message,
                customer_id=customer_id,
                pending_stage=previous_stage,
                source=source
            )

            if intelligence_response is not None:

                chat_graph.update_state(
                    config,
                    {
                        "messages": [
                            HumanMessage(content=message),
                            AIMessage(
                                content=intelligence_response
                            )
                        ],
                        "response": intelligence_response
                    }
                )

                return {
                    "response": intelligence_response,
                    "intent": None,
                    "stage": previous_stage,
                    "action": None
                }

            tracking_response = OrderTrackingAgent().process(
                message=normalized_message,
                customer_id=customer_id
            )

            if tracking_response is not None:

                chat_graph.update_state(
                    config,
                    {
                        "messages": [
                            HumanMessage(content=message),
                            AIMessage(content=tracking_response)
                        ],
                        "response": tracking_response,
                        "intent": None
                    }
                )

                print(
                    "[PERFORMANCE] Order tracking agent: "
                    f"{perf_counter() - tracking_started:.4f} "
                    "seconds"
                )

                return {
                    "response": tracking_response,
                    "intent": "ORDER_STATUS",
                    "stage": previous_stage,
                    "action": None
                }


            # ============================================
            # DIRECT CONVERSATION HANDLING
            # ============================================

            direct_response = None

            acknowledgements = {
                "ok",
                "okay",
                "alright",
                "thanks",
                "thank you",
                "got it",
                "understood",
                "cool"
            }

            cancellation_commands = {
                "cancel",
                "cancel request",
                "cancel pending order",
                "cancel pending request",
                "cancel purchase",
                "never mind",
                "nevermind"
            }

            if not previous_stage:

                if normalized_message.replace("’", "'") in {
                    "no i don't need anything else",
                    "no, i don't need anything else",
                    "i don't need anything else",
                    "nothing else",
                    "no more",
                    "nothing more",
                    "that's all",
                    "thats all",
                    "that is all"
                }:

                    cart = self.get_active_cart(customer_id)

                    if cart and cart["items"]:

                        direct_response = (
                            "Your medicines remain in your cart. "
                            "Say 'checkout' whenever you are "
                            "ready to proceed."
                        )

                    else:

                        direct_response = (
                            "No problem. Nothing has been added "
                            "to your cart. Let me know if you "
                            "need anything later."
                        )

                elif normalized_message in acknowledgements:

                    direct_response = (
                        "You're welcome. Let me know "
                        "if you need anything else."
                    )

                elif normalized_message in cancellation_commands:

                    direct_response = (
                        "There is no pending medicine "
                        "request to cancel. "
                        "Your existing orders and cart "
                        "have not been changed."
                    )

                else:

                    tokens = re.findall(
                        r"\w+",
                        normalized_message
                    )

                    if tokens and all(
                        token in {"yes", "y", "yeah", "yep"}
                        for token in tokens
                    ):

                        direct_response = (
                            "Please tell me which medicine "
                            "you need, including its quantity "
                            "and strength."
                        )

                    elif tokens and all(
                        token in {"no", "n", "nope"}
                        for token in tokens
                    ):

                        direct_response = (
                            "No problem. Let me know "
                            "if you need anything else."
                        )

            if direct_response is not None:

                chat_graph.update_state(
                    config,
                    {
                        "messages": [
                            HumanMessage(content=message),
                            AIMessage(content=direct_response)
                        ],
                        "response": direct_response,
                        "intent": None
                    }
                )

                print(
                    "[PERFORMANCE] Direct conversation response"
                )

                return {
                    "response": direct_response,
                    "intent": None,
                    "stage": None,
                    "action": None
                }

            greetings = {
                "hi",
                "hello",
                "hey",
                "good morning",
                "good afternoon",
                "good evening",
                "hello there",
                "hi there",
                "hey there",
                "namaste"
            }

            if normalized_message in greetings:

                started = perf_counter()

                if previous_stage:

                    response_text = (
                        "Hello! We can continue your previous "
                        "request, or you can tell me what else "
                        "you need."
                    )

                else:

                    response_text = (
                        "Hello! Welcome to PharmAgent.\n\n"
                        "I can help you find medicines, "
                        "check availability, manage your cart, "
                        "track orders and complete checkout.\n\n"
                        "How can I help you today?"
                    )

                chat_graph.update_state(
                    config,
                    {
                        "messages": [
                            HumanMessage(content=message),
                            AIMessage(content=response_text)
                        ],
                        "response": response_text,
                        "intent": None
                    }
                )

                print(
                    f"[PERFORMANCE] Direct greeting: "
                    f"{perf_counter() - started:.2f} seconds"
                )

                return {
                    "response": response_text,
                    "intent": "GENERAL",
                    "stage": previous_stage,
                    "action": None
                }

            clear_commands = {
                "clear cart",
                "clear my cart",
                "empty cart",
                "empty my cart",
                "remove everything from my cart",
                "remove all items from my cart",
                "delete all items from my cart"
            }

            if (
                normalized_message in clear_commands
                or previous_stage == "CONFIRM_CLEAR_CART"
            ):

                next_pending = None

                if normalized_message in clear_commands:

                    cart = self.get_active_cart(customer_id)

                    if not cart or not cart["items"]:

                        response_text = (
                            "Your cart is already empty."
                        )

                    else:

                        next_pending = {
                            "stage": "CONFIRM_CLEAR_CART",
                            "cart_id": cart["cart_id"],
                            "expected_items": get_cart_snapshot(cart)
                        }

                        response_text = (
                            "This will remove all medicines "
                            "from your cart.\n\n"
                            + cart_agent.summarize(cart)
                            + "\n\nAre you sure? Reply yes or no."
                        )

                elif normalized_message in {
                    "yes",
                    "confirm",
                    "yes clear my cart",
                    "confirm clear cart"
                }:

                    try:

                        clear_cart(
                            cart_id=previous_pending["cart_id"],
                            customer_id=customer_id,
                            expected_items=previous_pending[
                                "expected_items"
                            ]
                        )

                        response_text = (
                            "Your cart has been cleared "
                            "successfully.\n\n"
                            "Would you like to order anything?"
                        )

                    except ValueError as error:

                        response_text = str(error)

                elif normalized_message in {
                    "no",
                    "cancel",
                    "don't clear",
                    "keep my cart"
                }:

                    response_text = (
                        "Clear cart cancelled. "
                        "Your medicines have not been removed."
                    )

                else:

                    next_pending = previous_pending

                    response_text = (
                        "Please reply yes to clear your cart "
                        "or no to keep your medicines."
                    )

                chat_graph.update_state(
                    config,
                    {
                        "messages": [
                            HumanMessage(content=message),
                            AIMessage(content=response_text)
                        ],
                        "response": response_text,
                        "pending_order": stamp_confirmation(
                            next_pending,
                            previous_pending
                        ),
                        "intent": None
                    }
                )

                return {
                    "response": response_text,
                    "intent": None,
                    "stage": (
                        next_pending.get("stage")
                        if next_pending
                        else None
                    ),
                    "action": None
                }


            checkout_commands = {
                "checkout",
                "proceed to checkout",
                "check out",
                "checkout my cart",
                "recheck checkout"
            }

            if message.casefold().strip().rstrip(".?!") in checkout_commands:

                from app.agents.chat_agent import (
                    build_checkout_response
                )

                cart = self.get_active_cart(customer_id)

                if not cart or not cart["items"]:

                    return {
                        "response": "Your cart is empty.",
                        "intent": None,
                        "stage": None,
                        "action": None
                    }

                first_item = cart["items"][0]

                checkout_pending = {
                    "medicine": first_item["product_name"],
                    "quantity": first_item["quantity"],
                    "product_id": first_item["product_id"],
                    "cart_id": cart["cart_id"]
                }

                checkout_result = build_checkout_response(
                    cart_id=cart["cart_id"],
                    customer_id=customer_id,
                    pending=checkout_pending
                )

                pending = (
                    checkout_result.get("pending_order")
                    or {}
                )

                stage = pending.get("stage")

                response_text = checkout_result["response"]

                action = None

                if stage == "CHECKOUT_VALIDATED":

                    action = {
                        "type": "AWAIT_PAYMENT_CONFIRMATION",
                        "cart_id": cart["cart_id"]
                    }

                elif stage == "CHECKOUT_ON_HOLD":

                    validation = validate_payment_eligibility(
                        cart_id=cart["cart_id"],
                        customer_id=customer_id
                    )

                    for item in validation.get("items", []):

                        if (
                            item["prescription_status"] == "TRUE"
                            and item["prescription_verification_status"] in {
                                "MISSING",
                                "REJECTED",
                                "EXPIRED",
                                "INSUFFICIENT_QUANTITY"
                            }
                        ):

                            action = {
                                "type": "UPLOAD_PRESCRIPTION",
                                "cart_id": cart["cart_id"],
                                "product_id": item["product_id"]
                            }

                            break

                chat_graph.update_state(
                    config,
                    {
                        "messages": [
                            HumanMessage(content=message),
                            AIMessage(content=response_text)
                        ],
                        "pending_order": stamp_confirmation(
                            pending,
                            previous_pending
                        ),
                        "response": response_text,
                        "intent": None
                    }
                )

                return {
                    "response": response_text,
                    "intent": None,
                    "stage": stage,
                    "action": action
                }

            cart_message = message

            read_only_patterns = [
                (
                    r"^(show|view|display|open) (me )?(my |the )?cart$",
                    "Show my cart"
                ),
                (
                    r"^what is (in|inside) (my |the )?cart$",
                    "Show my cart"
                ),
                (
                    r"^(what is|what's|tell me|show me|how much is) "
                    r"(my |the )?total( price| cost| amount| bill)?$",
                    "How much is my total"
                ),
                (
                    r"^(cart total|total price|total cost|total amount|total bill)$",
                    "How much is my total"
                ),
                (
                    r"^how much (do i have to|should i|do i need to) pay$",
                    "How much is my total"
                )
            ]

            query = re.sub(
                r"\b(please|kindly)\b",
                "",
                normalized_message
            )

            query = re.sub(r"\s+", " ", query).strip()

            for pattern, canonical_command in read_only_patterns:

                if re.fullmatch(pattern, query):

                    cart_message = canonical_command

                    break

            cart_started = perf_counter()






            # Voice cart mutations require explicit confirmation.

            if previous_stage == "CONFIRM_VOICE_CART_EDIT":

                next_pending = previous_pending

                if normalized_message in {
                    "no", "cancel", "stop"
                }:

                    response_text = (
                        "Cart change cancelled. "
                        "Your cart has not been modified."
                    )

                    next_pending = None

                elif normalized_message in {
                    "yes", "confirm", "yes confirm"
                }:

                    try:

                        cart_agent.edit_cart(
                            customer_id=customer_id,
                            cart_id=previous_pending["cart_id"],
                            product_id=previous_pending["product_id"],
                            quantity=previous_pending["quantity"],
                            expected_items=previous_pending[
                                "expected_items"
                            ]
                        )

                        updated_cart = self.get_active_cart(
                            customer_id
                        )

                        response_text = (
                            "Cart updated successfully.\n\n"
                            + cart_agent.summarize(updated_cart)
                            + "\n\nWould you like anything else?"
                        )

                    except ValueError as error:

                        response_text = str(error)

                    except KeyError:

                        response_text = (
                            "This confirmation is no longer valid. "
                            "Please repeat your cart command."
                        )

                    next_pending = None

                else:

                    response_text = (
                        previous_pending["confirmation_message"]
                        + "\n\nReply yes to confirm or no to cancel."
                    )

                chat_graph.update_state(
                    config,
                    {
                        "messages": [
                            HumanMessage(content=message),
                            AIMessage(content=response_text)
                        ],
                        "response": response_text,
                        "intent": None,
                        "pending_order": stamp_confirmation(
                            next_pending,
                            previous_pending
                        )
                    }
                )

                return {
                    "response": response_text,
                    "intent": None,
                    "stage": (
                        next_pending.get("stage")
                        if next_pending else None
                    ),
                    "action": None
                }

            editing_pending_quantity = (
                previous_stage in {"SELECT_QUANTITY", "SELECT_STRENGTH", "SELECT_PRODUCT", "CONFIRM_PRODUCT"}
                and normalized_message.startswith("make it ")
            )
            cart_result = None if editing_pending_quantity else cart_agent.process(
                message=cart_message,
                customer_id=customer_id,
                pending=previous_pending,
                confirmation_only=(source == "voice")
            )

            if (
                cart_result is not None
                and cart_result.get("confirmation")
            ):

                next_pending = stamp_confirmation(
                    cart_result["confirmation"],
                    previous_pending
                )

                response_text = cart_result["response"]

                chat_graph.update_state(
                    config,
                    {
                        "messages": [
                            HumanMessage(content=message),
                            AIMessage(content=response_text)
                        ],
                        "response": response_text,
                        "intent": None,
                        "pending_order": next_pending
                    }
                )

                return {
                    "response": response_text,
                    "intent": None,
                    "stage": "CONFIRM_VOICE_CART_EDIT",
                    "action": None
                }

            if cart_result is not None:

                print(
                    f"[PERFORMANCE] Direct cart operation: "
                    f"{perf_counter() - cart_started:.2f} seconds"
                )

            if cart_result is not None:

                response_text = cart_result["response"]

                state_update = {
                    "messages": [
                        HumanMessage(content=message),
                        AIMessage(content=response_text)
                    ],
                    "response": response_text,
                    "intent": None
                }

                if cart_result["changed"]:
                    state_update["pending_order"] = cart_result.get("cart_context")

                chat_graph.update_state(
                    config,
                    state_update
                )

                return {
                    "response": response_text,
                    "intent": None,
                    "stage": (
                        (cart_result.get("cart_context") or {}).get("stage")
                        if cart_result["changed"]
                        else previous_stage
                    ),
                    "action": None
                }

            try:

                result = run_chat_agent(
                    user_message=message,
                    customer_id=customer_id,
                    conversation_id=conversation_id,
                    source=source
                )

            except (
                httpx.ConnectError,
                httpx.TimeoutException,
                ConnectionError,
                ResponseError
            ) as failure:

                from app.services.recovery_service import report_ollama_unavailable

                try:
                    if getattr(failure, "status_code", None) not in {400, 422}:
                        report_ollama_unavailable()
                except Exception as error:
                    logger.warning("Could not record AI recovery job (%s)", type(error).__name__)
                logger.warning("AI processing service unavailable")

                response_text = (
                    "The AI processing service is "
                    "temporarily unavailable.\n\n"
                    "Please check your cart before "
                    "retrying your medicine request.\n\n"
                    "You can still use the manual medicine "
                    "catalogue and cart."
                )

                current_state = (
                    chat_graph.get_state(config).values
                )

                current_pending = (
                    current_state.get("pending_order") or {}
                )

                chat_graph.update_state(
                    config,
                    {
                        "messages": [
                            AIMessage(content=response_text)
                        ],
                        "response": response_text,
                        "intent": None
                    }
                )

                return {
                    "response": response_text,
                    "intent": None,
                    "stage": current_pending.get("stage"),
                    "action": None,
                    "decision": "SERVICE_UNAVAILABLE"
                }

            intent = result.get("intent")

            pending = result.get("pending_order") or {}

            stage = pending.get("stage")

            if previous_stage == "CHECKOUT_VALIDATED" and stage == "PAYMENT_READY":
                from app.services.conversational_delivery import start_delivery
                next_pending, response_text = start_delivery(customer_id, pending)
                next_pending = stamp_confirmation(next_pending)
                chat_graph.update_state(config, {"messages": [AIMessage(content=response_text)], "pending_order": next_pending, "response": response_text})
                return {"response": response_text, "intent": None, "stage": next_pending.get("stage") if next_pending else None, "action": None}

            cart_id = pending.get("cart_id")

            action = None

            if isinstance(cart_id, int) and cart_id > 0:

                customer_carts = get_customer_carts(
                    customer_id
                )

                valid_cart = any(
                    cart["cart_id"] == cart_id
                    and cart["status"] == "ACTIVE"
                    for cart in customer_carts
                )

                if valid_cart:

                    if stage == "CHECKOUT_ON_HOLD":

                        validation = validate_payment_eligibility(
                            cart_id=cart_id,
                            customer_id=customer_id
                        )

                        for item in validation.get("items", []):

                            if (
                                item["prescription_status"] == "TRUE"
                                and item["prescription_verification_status"] in {
                                    "MISSING",
                                    "REJECTED",
                                    "EXPIRED",
                                    "INSUFFICIENT_QUANTITY"
                                }
                            ):

                                action = {
                                    "type": "UPLOAD_PRESCRIPTION",
                                    "cart_id": cart_id,
                                    "product_id": item["product_id"]
                                }

                                break

                    elif stage == "CHECKOUT_VALIDATED":

                        action = {
                            "type": "AWAIT_PAYMENT_CONFIRMATION",
                            "cart_id": cart_id
                        }


            visible_candidates = catalogue_product_page(
                pending.get("candidates", []), pending.get("candidate_page", 0)
            ) if stage == "SELECT_PRODUCT" else pending.get("candidates", [])
            return {
                "response": (
                    result.get("response")
                    or "I couldn't process your request."
                ),
                "intent": intent.intent if intent else None,
                "stage": stage,
                "action": action,
                "candidates": [
                    {**candidate, "select_command": (
                        f"select-catalogue-product {candidate['product_id']} {pending['confirmation_created_at']}"
                    )}
                    for candidate in visible_candidates
                ] if stage in {"SELECT_PRODUCT", "SELECT_STRENGTH"} and pending.get("confirmation_created_at") else [],
            }


supervisor_agent = SupervisorAgent()