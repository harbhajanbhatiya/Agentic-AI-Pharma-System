import re

from app.services.order_extraction_service import NUMBER_PATTERN, parse_quantity
from app.services.cart_service import (
    get_cart,
    get_customer_carts,
    update_cart_quantity,
    remove_from_cart,
    get_cart_snapshot
)


class CartAgent:

    @staticmethod
    def normalize(value):

        return " ".join(
            re.findall(r"\w+", value.casefold())
        )

    def get_active_cart(self, customer_id):

        carts = get_customer_carts(customer_id)

        active = [
            cart for cart in carts
            if cart["status"] == "ACTIVE"
        ]

        if not active:
            return None

        cart_id = max(
            active,
            key=lambda cart: cart["cart_id"]
        )["cart_id"]

        return get_cart(cart_id)

    def summarize(self, cart):

        if not cart or not cart["items"]:
            return "Your cart is currently empty."

        lines = ["Here is your current cart:\n"]

        for item in cart["items"]:

            lines.append(
                f"- {item['product_name']}\n"
                f"  Quantity: {item['quantity']}\n"
                f"  Subtotal: ₹{item['subtotal']:.2f}"
            )

        lines.append(
            f"\nCart total: ₹{cart['total_amount']:.2f}"
        )

        return "\n".join(lines)

    def resolve_item(self, cart, medicine, pending):

        items = cart["items"]

        query = self.normalize(medicine)

        if query in {"it", "this", "that", "this medicine", "that medicine", "last medicine", ""}:

            if pending.get("cart_id") == cart["cart_id"]:

                product_id = pending.get("product_id")

                matches = [
                    item for item in items
                    if item["product_id"] == product_id
                ]

                if len(matches) == 1:
                    return matches

            if len(items) == 1:
                return items

            return []

        exact = [
            item for item in items
            if self.normalize(item["product_name"]) == query
        ]

        if exact:
            return exact

        return [
            item for item in items
            if query in self.normalize(item["product_name"])
        ]

    def edit_cart(
        self,
        customer_id,
        cart_id,
        product_id,
        quantity=None,
        expected_items=None
    ):

        if quantity is None:

            return remove_from_cart(
                cart_id=cart_id,
                product_id=product_id,
                customer_id=customer_id,
                expected_items=expected_items
            )

        return update_cart_quantity(
            cart_id=cart_id,
            product_id=product_id,
            quantity=quantity,
            customer_id=customer_id,
            expected_items=expected_items
        )





    @staticmethod
    def normalize_quantity_command(text):

        numbers = {
            "one": "1",
            "two": "2",
            "three": "3",
            "four": "4",
            "five": "5",
            "six": "6",
            "seven": "7",
            "eight": "8",
            "nine": "9",
            "ten": "10",
            "eleven": "11",
            "twelve": "12",
            "twenty": "20"
        }

        pattern = (
            r"^(?:make|change|set|update)\s+"
            r"(?:it|them|that|this)\s+"
            r"(?:to\s+)?([a-z]+|\d+)$"
        )

        match = re.fullmatch(pattern, text)

        if match:

            quantity = match.group(1)

            quantity = numbers.get(
                quantity,
                quantity
            )

            if quantity.isdigit():

                return f"make it {quantity}"

        return text



    def process_read_only(self, message, customer_id):

        text = message.casefold().strip().rstrip(".?!।॥")
        text = " ".join(text.split())

        view_commands = {
            "show my cart",
            "view cart",
            "view my cart",
            "show cart",
            "what is in my cart",
            "what's in my cart",
            "show my basket",
            "what have i added",
            "anything in my cart",
            "what did i add",
            "show cart items",
            "list my medicines",
            "show my medicines",
            "what medicines are in my cart"
        }

        total_commands = {
            "check total",
            "check cart total",
            "cart total",
            "show total",
            "show cart total",
            "how much is my total",
            "how much is my cart",
            "how much is my bill",
            "what is my total",
            "what's my total",
            "total amount",
            "total price",
            "check bill",
            "show bill",
            "how much do i need to pay",
            "how much do i have to pay"
        }

        count_commands = {
            "how many items",
            "how many items in my cart",
            "how many medicines",
            "how many products",
            "cart quantity",
            "check quantity",
            "count my items"
        }

        if text not in (
            view_commands | total_commands | count_commands
        ):
            return None

        cart = self.get_active_cart(customer_id)

        if not cart or not cart["items"]:

            return {
                "response": (
                    "Your cart is currently empty. "
                    "Your cart total is ₹0.00."
                ),
                "changed": False
            }

        if text in total_commands:

            response = (
                f"Your current cart total is "
                f"₹{cart['total_amount']:.2f}.\n\n"
                "Prescription and availability checks "
                "apply before payment."
            )

        elif text in count_commands:

            products = len(cart["items"])

            quantity = sum(
                item["quantity"]
                for item in cart["items"]
            )

            response = (
                f"Your cart contains {products} "
                f"different product(s), with a total "
                f"quantity of {quantity}."
            )

        else:

            response = self.summarize(cart)

        return {
            "response": response,
            "changed": False
        }


    def process(
        self,
        message,
        customer_id,
        pending,
        confirmation_only=False
    ):

        text = message.casefold().strip().rstrip(".?!")

        text = " ".join(text.split())

        if re.fullmatch(
            r"(?:make|change|set|update)\s+them\s+.+",
            text
        ):

            return {
                "response": (
                    "Please specify which medicine you "
                    "want to change and its new quantity."
                ),
                "changed": False
            }

        text = {
            "remove the last medicine": "remove last medicine",
            "add another one": "add one more",
        }.get(text, text)
        text = self.normalize_quantity_command(text)

        pending = pending or {}

        view_commands = {
            "show my cart",
            "view cart",
            "view my cart",
            "show cart",
            "what is in my cart",
            "what's in my cart",
            "cart total",
            "show cart total",
            "how much is my total",
            "how much is my cart",
            "show my basket"
        }

        read_only_result = self.process_read_only(
            message,
            customer_id
        )

        if read_only_result is not None:
            return read_only_result


        remove_match = re.fullmatch(
            r"(?:remove|delete)\s+(.+?)(?:\s+from\s+(?:my\s+)?cart)?",
            text
        )

        quantity_match = re.fullmatch(
            r"(?:change|update|set)\s+(.+?)"
            r"\s+(?:quantity\s+)?to\s+(\d+)",
            text
        )

        relative_match = re.fullmatch(
            r"(?:make|change|set)\s+it\s+"
            r"(?:to\s+)?(\d+)",
            text
        )

        increment_match = re.fullmatch(rf"add ({NUMBER_PATTERN}) more(?: (?:units?|of (?:it|that)))?", text)

        if not any((remove_match, quantity_match, relative_match, increment_match)):
            return None

        cart = self.get_active_cart(customer_id)

        if not cart or not cart["items"]:

            return {
                "response": "Your cart is empty.",
                "changed": False
            }

        quantity = None

        if remove_match:

            medicine = remove_match.group(1)

        elif quantity_match:

            medicine = quantity_match.group(1)
            quantity = int(quantity_match.group(2))

        else:
            medicine = "it"
            if relative_match:
                quantity = int(relative_match.group(1))

        matches = self.resolve_item(
            cart,
            medicine,
            pending
        )

        if len(matches) != 1:

            names = "\n".join(
                f"- {item['product_name']}"
                for item in (matches or cart["items"])
            )

            return {
                "response": (
                    "Please specify which medicine "
                    "you want to modify.\n\n" + names
                ),
                "changed": False
            }


        item = matches[0]
        if increment_match:
            quantity = item["quantity"] + parse_quantity(increment_match[1])



        if quantity is not None and quantity <= 0:

            return {
                "response": "Quantity must be greater than zero.",
                "changed": False
            }

        if confirmation_only:

            if quantity is None:

                confirmation_message = (
                    "Please confirm this cart change:\n\n"
                    f"Medicine: {item['product_name']}\n"
                    f"Current quantity: {item['quantity']}\n"
                    "Action: Remove medicine from cart."
                )

            else:

                confirmation_message = (
                    "Please confirm this cart change:\n\n"
                    f"Medicine: {item['product_name']}\n"
                    f"Current quantity: {item['quantity']}\n"
                    f"New quantity: {quantity}"
                )

            return {
                "response": (
                    confirmation_message
                    + "\n\nReply yes to confirm or no to cancel."
                ),
                "changed": False,
                "confirmation": {
                    "stage": "CONFIRM_VOICE_CART_EDIT",
                    "cart_id": cart["cart_id"],
                    "product_id": item["product_id"],
                    "product_name": item["product_name"],
                    "quantity": quantity,
                    "expected_items": get_cart_snapshot(cart),
                    "confirmation_message": confirmation_message
                }
            }


        try:

            self.edit_cart(
                customer_id=customer_id,
                cart_id=cart["cart_id"],
                product_id=item["product_id"],
                quantity=quantity,
                expected_items=get_cart_snapshot(cart) if increment_match else None,
            )

        except ValueError as error:

            return {
                "response": str(error),
                "changed": False
            }

        if quantity is None:

            response = (
                f"{item['product_name']} has been "
                "removed from your cart."
            )

        else:

            response = (
                f"Updated {item['product_name']} "
                f"quantity to {quantity}."
            )

        updated_cart = get_cart(cart["cart_id"])

        return {
            "response": (
                response + "\n\n"
                + self.summarize(updated_cart)
                + "\n\nWould you like anything else?"
            ),
            "changed": True,
            "cart_context": {
                "stage": "ADDED_TO_CART", "cart_id": cart["cart_id"], "product_id": item["product_id"],
                "medicine": item["product_name"], "quantity": quantity,
            } if quantity is not None else None,
        }


cart_agent = CartAgent()
