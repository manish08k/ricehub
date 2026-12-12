"""Written content for search and AI answers. Plain, self-contained sentences with the answer first.
These are general facts about rice and how RiceHub works. Review them, and add your own data and photos over time.
Change CONTENT_UPDATED whenever you edit anything here: it is shown to readers and sent to search engines."""

CONTENT_UPDATED = "2026-12-05"

VARIETY_INFO = {
    "Basmati": ("Basmati is a long-grain, aromatic rice that cooks into dry, separate, fluffy grains. It is the usual choice for biryani and pulao. Aged basmati swells more and turns out less sticky.",
                "biryani, pulao and fried rice"),
    "Sona Masoori": ("Sona Masoori is a lightweight, medium-grain rice grown mainly in Karnataka, Andhra Pradesh and Telangana. It cooks soft and not sticky, and is a common everyday rice for South Indian meals.",
                     "daily meals, sambar rice and curd rice"),
    "Ponni": ("Ponni is a soft, medium-grain rice popular in Tamil Nadu and Karnataka. It is mostly used for everyday meals, and it is sold both raw and parboiled.",
              "daily meals and South Indian cooking"),
    "Matta (Rosematta)": ("Matta, also called Rosematta or Kerala red rice, is a parboiled rice with a reddish-brown bran, a thick grain and an earthy taste. It is the traditional rice of Kerala meals.",
                          "Kerala-style meals and kanji"),
    "IR64": ("IR64 is a high-yielding, long-slender-grain variety grown widely across India. It is usually sold as an affordable rice, raw or parboiled, for daily and bulk use.",
             "everyday cooking and bulk buying"),
    "BPT 5204 (Samba)": ("BPT 5204, also called Samba Mahsuri, is a medium-slender, soft-cooking rice from Andhra Pradesh. It is a staple in Andhra Pradesh, Telangana and Karnataka.",
                         "everyday meals and tiffin"),
    "Jeera Samba": ("Jeera Samba, also called Seeraga Samba, is a small, aromatic grain from Tamil Nadu. It is used mainly for biryani where a lighter grain than basmati is wanted.",
                    "biryani and special-occasion rice"),
    "Kolam": ("Kolam is a short, slender, soft-cooking rice grown mainly in Maharashtra. It is sold as an everyday rice.",
              "everyday meals"),
    "Black Rice": ("Black rice has a dark purple-black bran rich in anthocyanin pigments and a nutty taste. It usually needs longer cooking than white rice.",
                   "salads, kheer and health-focused cooking"),
    "Brown Rice": ("Brown rice is whole-grain rice with the bran layer kept. It has more fibre than polished white rice and takes longer to cook.",
                   "health-focused meals"),
    "Parboiled": ("Parboiled rice is boiled in the husk before milling. The grains stay firm and separate when cooked and are less likely to break.",
                  "daily meals, hotels and canteens"),
    "Raw Rice": ("Raw rice is white rice that is milled without being parboiled first. It cooks softer and a little stickier than parboiled rice.",
                 "soft everyday meals"),
    "Paddy (unmilled)": ("Paddy is rice still in its husk. Rice mills buy paddy to hull and polish into rice.",
                         "mills that process their own rice"),
}

# Each guide: slug -> (title, short description, [(question heading, answer paragraph or list)], related varieties)
GUIDES = {
    "buy-rice-in-bulk": (
        "How to buy rice in bulk",
        "A short checklist before you buy rice by the quintal or tonne: quality numbers, a sample, safe payment, and what to do if something is wrong.",
        [("How do I buy rice in bulk without getting cheated?",
          "Buy from a verified seller, ask for a sample, pay through a method that holds the money until delivery, and check the rice before you confirm delivery. On RiceHub the payment stays held until you confirm, and a 4-digit delivery code stops anyone from marking the order delivered without you."),
         ("What should I check on the product page?",
          ["Variety and grade: match what your customers ask for.", "Moisture and broken grain: lower moisture stores better, and around 12 to 14 percent is typical for milled rice. Less broken grain means a higher grade.",
           "Harvest year: new-crop rice often cooks stickier than rice aged for several months.", "Minimum order and bulk price: many sellers give a lower price per kg above a set quantity."]),
         ("Should I ask for a sample first?", "Yes, for any large order. Where a seller offers a sample, order a small quantity first and cook it the way you normally would. Then place the full order."),
         ("What if the rice is not as described?",
          "Report a problem with photos before you confirm delivery. The payment stays frozen while it is reviewed. If the seller does not reply within 48 hours, RiceHub refunds the buyer in full."),
         ("How long should a seller take to ship?", "On RiceHub a seller must accept an order within 48 hours and ship within 5 days. If they do not, the order is cancelled and any payment is refunded.")],
        ["Basmati", "Sona Masoori", "Parboiled"]),
    "wholesale-vs-retail-rice": (
        "Wholesale vs retail rice: what is the difference?",
        "Wholesale rice is sold in large quantities at a lower price per kg. Retail rice is sold in small quantities at a higher price per kg.",
        [("What counts as wholesale rice?",
          "Wholesale means buying above a minimum quantity that the seller sets, often 500 kg or more. The seller lists a bulk price per kg for that quantity. Each seller on RiceHub sets their own minimum."),
         ("Why is retail rice dearer per kg?", "Small orders cost the seller more to pack, handle and deliver per kg. Bulk orders spread those costs over more rice."),
         ("Who should buy wholesale?", "Kirana shops, hotels, caterers, canteens and families who buy for a whole year can all save by ordering in bulk, if they can store it dry and away from pests."),
         ("Can the same seller offer both?", "Yes. A RiceHub listing can show a retail price per kg and a lower wholesale price above a minimum quantity.")],
        ["Raw Rice", "IR64", "Ponni"]),
    "basmati-vs-sona-masoori": (
        "Basmati vs Sona Masoori: which rice should you buy?",
        "Buy basmati for biryani and pulao, where long, dry, separate grains matter. Buy Sona Masoori for everyday meals, where a soft, light rice is wanted.",
        [("What is the main difference?",
          ["Grain: basmati is long and slender; Sona Masoori is shorter and medium-grain.", "Aroma: basmati is strongly aromatic; Sona Masoori is mild.",
           "Texture: basmati cooks dry and fluffy; Sona Masoori cooks soft and not sticky.", "Typical use: basmati for biryani and pulao; Sona Masoori for daily meals, sambar rice and curd rice."]),
         ("Which is cheaper?", "Sona Masoori is usually cheaper per kg than basmati. Prices change with harvest and demand, so compare current listings on RiceHub."),
         ("Which one is better for a restaurant?", "Many restaurants use both: basmati for biryani and pulao, and Sona Masoori or a parboiled rice for daily meals.")],
        ["Basmati", "Sona Masoori"]),
    "how-to-sell-rice-online": (
        "How to sell rice online directly to buyers",
        "List your rice with a clear photo, a price per kg and your stock. Accept orders within 48 hours, ship within 5 days and take the buyer's delivery code to get paid.",
        [("How do I start selling on RiceHub?", "Create an account with your phone number, add a product with a photo, a price and the stock you have, and keep your stock updated. Farmers, FPOs and rice mills can all sell."),
         ("How do I get paid?", "The buyer's payment is held safely. After you ship, the buyer gives you a 4-digit delivery code, or confirms delivery in the app, and the money goes to your wallet. You can then withdraw it to your bank."),
         ("How do I get more orders?", "Reply fast, ship on time and keep stock current. RiceHub shows 'Fast replies' and 'Ships on time' badges and ranks reliable sellers higher. Verified sellers (KYC) are also marked."),
         ("What happens if I do not respond?", "An order you do not accept within 48 hours is cancelled and refunded, and so is one you do not ship within 5 days. If a buyer reports a problem and you do not answer in 48 hours, the buyer is refunded.")],
        ["Raw Rice", "Parboiled"]),
}

HOW_IT_WORKS = [
    ("What is RiceHub?", "RiceHub is an online marketplace where farmers, FPOs and rice mills sell rice directly to shops, restaurants and households, in bulk or by the kilo, with no middlemen."),
    ("How does buying work?", "Search for a variety, compare sellers by price, rating and distance, add to the cart and pay. The seller accepts the order, ships it, and gives you a 4-digit delivery code at the door."),
    ("Is my payment safe?", "Your payment is held until you confirm delivery. If the seller does not accept within 48 hours or ship within 5 days, the order is cancelled and refunded."),
    ("What if something is wrong with the rice?", "Report a problem with photos before you confirm delivery. The money stays frozen while it is reviewed, and if the seller does not respond within 48 hours you are refunded in full."),
    ("How are sellers checked?", "Sellers can be verified with identity and GST or FPO details, and buyers leave ratings after delivery. Sellers who keep cancelling or never reply drop out of search."),
]
