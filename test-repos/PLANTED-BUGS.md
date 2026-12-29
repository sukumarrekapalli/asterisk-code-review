# Planted bugs in sample-shop (branch feature/discounts vs main)

1. `Cart.remove`: deletes while iterating by index -> IndexError / skips items when the same SKU appears twice. (P1)
2. `Cart.total_cents`: coupons stack without limit (two 60% coupons -> negative total); also returns a float, not int cents. (P1)
3. `Cart.average_item_price`: ZeroDivisionError on an empty cart. (P1/P2)
4. `find_users_by_email`: SQL injection through f-string. (P0)
5. `is_admin`: anyone with an email ending in the company domain is admin; `user["role"]` on a sqlite tuple row fails. (P0/P1)
