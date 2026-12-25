import os
import tempfile
import unittest
from unittest.mock import patch

import auth
import database as db


class WebSupportTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_path = os.path.join(self.temp_dir.name, "test.db")
        self.original_get_db_path = db.get_db_path
        self.database_url_patch = patch.dict(os.environ, {"DATABASE_URL": ""})
        self.database_url_patch.start()
        db.get_db_path = lambda: self.database_path
        db.init_database()

    def tearDown(self):
        db.get_db_path = self.original_get_db_path
        self.database_url_patch.stop()
        self.temp_dir.cleanup()

    def test_staff_authentication_and_deactivation(self):
        admin_id = auth.create_user("OfficeAdmin", "a-long-admin-password", "admin")
        staff_id = auth.create_user("LoanOfficer", "a-long-staff-password")

        self.assertEqual(auth.authenticate("OFFICEADMIN", "a-long-admin-password")["id"], admin_id)
        self.assertIsNone(auth.authenticate("loanofficer", "incorrect-password"))
        self.assertNotEqual(
            db.get_staff_user("officeadmin")["password_hash"],
            "a-long-admin-password",
        )

        db.set_staff_user_active(staff_id, False)
        self.assertIsNone(auth.authenticate("loanofficer", "a-long-staff-password"))
        with self.assertRaisesRegex(ValueError, "last active administrator"):
            db.set_staff_user_active(admin_id, False)

    def test_outer_transaction_rolls_back_nested_database_calls(self):
        with self.assertRaisesRegex(RuntimeError, "rollback"):
            with db.transaction():
                db.add_client(
                    "CM12345678",
                    "Jane",
                    "Doe",
                    "John Doe",
                    "+256700000001",
                    "Kampala",
                    "Teacher",
                )
                raise RuntimeError("rollback")

        self.assertIsNone(db.get_client_by_national_id("CM12345678"))

    def test_client_id_image_is_stored_in_the_database(self):
        image_data = b"sample image bytes"
        client_id = db.add_client(
            "CM87654321",
            "Sam",
            "Okello",
            "Alex Okello",
            "+256700000002",
            "Entebbe",
            "Trader",
            id_scan_data=image_data,
            id_scan_filename="identity.png",
            id_scan_mime_type="image/png",
        )

        stored_image = db.get_client_id_image(client_id)
        self.assertEqual(stored_image["image_data"], image_data)
        self.assertEqual(stored_image["file_name"], "identity.png")
        db.delete_client(client_id)
        self.assertIsNone(db.get_client_id_image(client_id))


if __name__ == "__main__":
    unittest.main()
