-- Fixed project-owned test database. Application database is initialized by MYSQL_DATABASE.
CREATE DATABASE IF NOT EXISTS cityhub_test CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
GRANT ALL PRIVILEGES ON cityhub_test.* TO 'cityhub'@'%';
