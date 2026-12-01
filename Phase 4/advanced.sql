-- Phase 4: Advanced Features & Automation
-- MySQL 8.4
-- Database: retail_phase4
--
-- Inventory convention:
--   Positive Quantity = sale (reduces stock)
--   Negative Quantity = return (increases stock)
--
-- Stock_Level defaults to 1000 as a demonstration placeholder.
-- Replace this with actual opening inventory if reliable stock data exists.

USE retail_phase4;

-- ------------------------------------------------------------
-- 1. Supporting tables
-- CREATE TABLE IF NOT EXISTS keeps this script reusable.
-- ------------------------------------------------------------

CREATE TABLE IF NOT EXISTS Customer (
    Customer_ID VARCHAR(5) PRIMARY KEY,
    Country VARCHAR(100) NOT NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS Product (
    Stock_Code VARCHAR(6) PRIMARY KEY,
    Description VARCHAR(255) NOT NULL,
    Stock_Level INT NOT NULL DEFAULT 1000
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS Invoice (
    Invoice_ID VARCHAR(6) PRIMARY KEY,
    Customer_ID VARCHAR(5),
    Invoice_Date DATE NOT NULL,
    CONSTRAINT fk_invoice_customer
        FOREIGN KEY (Customer_ID)
        REFERENCES Customer(Customer_ID)
        ON DELETE CASCADE
        ON UPDATE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS Item (
    Item_Code VARCHAR(6) PRIMARY KEY,
    Quantity INT NOT NULL,
    Price DECIMAL(10,2) NOT NULL,
    Invoice_ID VARCHAR(6) NOT NULL,
    Stock_Code VARCHAR(6) NOT NULL,
    CONSTRAINT fk_item_invoice
        FOREIGN KEY (Invoice_ID)
        REFERENCES Invoice(Invoice_ID)
        ON DELETE CASCADE
        ON UPDATE CASCADE,
    CONSTRAINT fk_item_product
        FOREIGN KEY (Stock_Code)
        REFERENCES Product(Stock_Code)
        ON DELETE RESTRICT
        ON UPDATE CASCADE
) ENGINE=InnoDB;

-- ------------------------------------------------------------
-- 2. Inventory triggers
-- ------------------------------------------------------------

DROP TRIGGER IF EXISTS trg_inventory_after_insert;
DROP TRIGGER IF EXISTS trg_inventory_after_update;
DROP TRIGGER IF EXISTS trg_inventory_after_delete;

DELIMITER //

CREATE TRIGGER trg_inventory_after_insert
AFTER INSERT ON Item
FOR EACH ROW
BEGIN
    -- Positive quantity (sale) reduces stock.
    -- Negative quantity (return) increases stock.
    UPDATE Product
    SET Stock_Level = Stock_Level - NEW.Quantity
    WHERE Stock_Code = NEW.Stock_Code;
END//

CREATE TRIGGER trg_inventory_after_update
AFTER UPDATE ON Item
FOR EACH ROW
BEGIN
    -- Reverse the previous item's inventory effect.
    UPDATE Product
    SET Stock_Level = Stock_Level + OLD.Quantity
    WHERE Stock_Code = OLD.Stock_Code;

    -- Apply the new item's inventory effect.
    UPDATE Product
    SET Stock_Level = Stock_Level - NEW.Quantity
    WHERE Stock_Code = NEW.Stock_Code;
END//

CREATE TRIGGER trg_inventory_after_delete
AFTER DELETE ON Item
FOR EACH ROW
BEGIN
    -- Restore the inventory effect of the deleted item.
    UPDATE Product
    SET Stock_Level = Stock_Level + OLD.Quantity
    WHERE Stock_Code = OLD.Stock_Code;
END//

DELIMITER ;

-- ------------------------------------------------------------
-- 3. Stored procedure: GetCustomerInvoiceHistory
-- Returns every invoice for the requested customer, including
-- invoices without item rows (their total is reported as 0.00).
-- Negative item quantities represent returns and reduce the
-- net invoice total.
-- ------------------------------------------------------------

DROP PROCEDURE IF EXISTS GetCustomerInvoiceHistory;

DELIMITER //

CREATE PROCEDURE GetCustomerInvoiceHistory(
    IN p_CustomerID VARCHAR(5)
)
BEGIN
    SELECT
        i.Invoice_ID,
        i.Invoice_Date,
        COALESCE(ROUND(SUM(it.Quantity * it.Price), 2), 0.00)
            AS Total_Value
    FROM Invoice AS i
    LEFT JOIN Item AS it
        ON it.Invoice_ID = i.Invoice_ID
    WHERE i.Customer_ID = p_CustomerID
    GROUP BY
        i.Invoice_ID,
        i.Invoice_Date
    ORDER BY
        i.Invoice_Date DESC,
        i.Invoice_ID DESC;
END//

DELIMITER ;

-- ------------------------------------------------------------
-- 4. Verification commands (run separately after this script)
-- ------------------------------------------------------------
-- SHOW TRIGGERS;
-- SHOW PROCEDURE STATUS WHERE Db = 'retail_phase4';
-- CALL GetCustomerInvoiceHistory('TEST1');
