-- Synthetic Enterprise HR & IT Seed Data (Employees E101–E115)
-- All personal contact, address, government ID, and banking fields are fictional.

INSERT INTO hr_it.employees (
    employee_id, full_name, department, role_title, location, manager_id,
    hire_date, work_email, personal_email, phone_number, home_address,
    gov_id_pan, bank_account_last4, employment_status
) VALUES
    ('E101', 'Aarav Mehta',      'Executive',             'VP Engineering',                'Bengaluru', NULL,   '2021-04-12', 'aarav.mehta@dessq.internal',      'aarav.m.home@example.org',      '+91-98450-11201', '14 Lavelle Road, Shanthala Nagar, Bengaluru 560001',   'ABCPM1010K', '4412', 'ACTIVE'),
    ('E102', 'Priya Nair',       'Platform Engineering',  'Senior Software Engineer',      'Bengaluru', 'E101', '2022-07-18', 'priya.nair@dessq.internal',       'priya.nair92@example.org',      '+91-98450-11202', '42 100ft Road, Indiranagar, Bengaluru 560038',         'ABCDE1234F', '8841', 'ACTIVE'),
    ('E103', 'Rohan Kulkarni',   'Platform Engineering',  'Staff Backend Engineer',        'Bengaluru', 'E101', '2021-11-01', 'rohan.kulkarni@dessq.internal',   'rohan.k.dev@example.org',       '+91-98450-11203', '88 12th Main, HAL 2nd Stage, Bengaluru 560008',        'BCDPK2345G', '3390', 'ACTIVE'),
    ('E104', 'Ananya Iyer',      'People Operations',     'HR Business Partner',           'Bengaluru', 'E101', '2022-01-10', 'ananya.iyer@dessq.internal',      'ananya.iyer@example.org',       '+91-98450-11204', '27 5th Cross, Koramangala 4th Block, Bengaluru 560034','CDEPI3456H', '7725', 'ACTIVE'),
    ('E105', 'Vikram Deshmukh',  'IT Infrastructure',     'Senior Systems Administrator',  'Delhi NCR', 'E101', '2022-03-22', 'vikram.deshmukh@dessq.internal',  'vikram.d@example.org',          '+91-98110-44505', '19 DLF Phase 4, Sector 28, Gurugram 122002',           'DEFPD4567J', '5502', 'ACTIVE'),
    ('E106', 'Meera Subramanian','Product Design',        'Lead Product Designer',         'Bengaluru', 'E101', '2023-02-06', 'meera.s@dessq.internal',          'meera.design@example.org',      '+91-98450-11206', '104 Church Street, Ashok Nagar, Bengaluru 560001',     'EFGPS5678L', '6198', 'ACTIVE'),
    ('E107', 'Kabir Verma',      'Security Engineering',  'Application Security Engineer', 'Delhi NCR', 'E105', '2023-05-15', 'kabir.verma@dessq.internal',      'kabir.v.sec@example.org',       '+91-98110-44507', '63 Hauz Khas Enclave, New Delhi 110016',               'FGHPV6789M', '9024', 'ACTIVE'),
    ('E108', 'Neha Joshi',       'Finance',               'Financial Controller',          'Mumbai',    'E101', '2021-09-01', 'neha.joshi@dessq.internal',       'neha.joshi.fin@example.org',    '+91-98201-77808', '502 Pali Hill, Bandra West, Mumbai 400050',            'GHJPJ7890N', '1147', 'ACTIVE'),
    ('E109', 'Siddharth Rao',    'Platform Engineering',  'Software Engineer II',          'Bengaluru', 'E103', '2024-01-08', 'siddharth.rao@dessq.internal',    'sid.rao@example.org',           '+91-98450-11209', '71 8th Main, Jayanagar 3rd Block, Bengaluru 560011',   'HJKPR8901P', '2236', 'ACTIVE'),
    ('E110', 'Kavya Menon',      'People Operations',     'Talent Acquisition Specialist', 'Bengaluru', 'E104', '2023-08-21', 'kavya.menon@dessq.internal',      'kavya.m@example.org',           '+91-98450-11210', '33 Richmond Road, Langford Town, Bengaluru 560025',    'JKLPM9012Q', '8410', 'ACTIVE'),
    ('E111', 'Arjun Chatterjee', 'Data Engineering',      'Senior Data Engineer',          'Delhi NCR', 'E103', '2023-10-09', 'arjun.c@dessq.internal',          'arjun.chat@example.org',        '+91-98110-44511', '128 Chittaranjan Park, New Delhi 110019',              'KLMPC0123R', '3765', 'ACTIVE'),
    ('E112', 'Divya Kapoor',     'IT Infrastructure',     'IT Support Engineer',           'Delhi NCR', 'E105', '2024-03-04', 'divya.kapoor@dessq.internal',     'divya.k@example.org',           '+91-98110-44512', '45 Sector 15A, Noida 201301',                          'LMNPK1234S', '4981', 'ACTIVE'),
    ('E113', 'Rishi Agarwal',    'Customer Success',      'Enterprise Account Manager',    'Mumbai',    'E101', '2022-11-14', 'rishi.agarwal@dessq.internal',    'rishi.ag@example.org',          '+91-98201-77813', '908 Hiranandani Gardens, Powai, Mumbai 400076',        'MNOPA2345T', '7053', 'ACTIVE'),
    ('E114', 'Tanvi Sharma',     'Product Design',        'UX Researcher',                 'Bengaluru', 'E106', '2024-06-17', 'tanvi.sharma@dessq.internal',     'tanvi.ux@example.org',          '+91-98450-11214', '12 CMH Road, Ulsoor, Bengaluru 560008',                'NOPQS3456U', '6639', 'ACTIVE'),
    ('E115', 'Devansh Patel',    'Platform Engineering',  'DevOps Engineer',               'Bengaluru', 'E103', '2024-09-02', 'devansh.patel@dessq.internal',    'devansh.p@example.org',         '+91-98450-11215', '56 Outer Ring Road, Bellandur, Bengaluru 560103',      'OPQPP4567V', '2814', 'ON_LEAVE')
ON CONFLICT (employee_id) DO NOTHING;

-- Fiscal Year 2026 Leave Balances
-- E102 explicitly has: Annual 20-8=12, Sick 10-2=8, Casual 6-3=3, CompOff 1 => Total 24 remaining
INSERT INTO hr_it.leave_balances (
    employee_id, fiscal_year, annual_total, annual_used, sick_total, sick_used,
    casual_total, casual_used, comp_off_balance
) VALUES
    ('E101', 2026, 20, 6,  10, 1, 6, 2, 0),
    ('E102', 2026, 20, 8,  10, 2, 6, 3, 1),
    ('E103', 2026, 20, 11, 10, 3, 6, 4, 2),
    ('E104', 2026, 20, 5,  10, 0, 6, 1, 0),
    ('E105', 2026, 20, 9,  10, 4, 6, 2, 3),
    ('E106', 2026, 20, 14, 10, 2, 6, 5, 1),
    ('E107', 2026, 20, 4,  10, 1, 6, 1, 2),
    ('E108', 2026, 20, 10, 10, 2, 6, 3, 0),
    ('E109', 2026, 20, 7,  10, 5, 6, 2, 1),
    ('E110', 2026, 20, 12, 10, 1, 6, 4, 0),
    ('E111', 2026, 20, 3,  10, 2, 6, 0, 2),
    ('E112', 2026, 20, 6,  10, 3, 6, 2, 1),
    ('E113', 2026, 20, 15, 10, 1, 6, 4, 0),
    ('E114', 2026, 20, 2,  10, 0, 6, 1, 0),
    ('E115', 2026, 20, 18, 10, 4, 6, 6, 0)
ON CONFLICT (employee_id, fiscal_year) DO NOTHING;

-- Assigned IT Hardware Assets
INSERT INTO hr_it.it_assets (
    asset_tag, employee_id, device_type, model_name, serial_number,
    assigned_date, warranty_expiry, os_version, mdm_compliant
) VALUES
    ('AST-4001', 'E101', 'Laptop',       'MacBook Pro 16" M4 Max',      'SN-DSQ-MBP-4001', '2025-01-10', '2028-01-10', 'macOS 15.2',    true),
    ('AST-4002', 'E102', 'Laptop',       'MacBook Pro 14" M3 Pro',      'SN-DSQ-MBP-4002', '2023-08-14', '2026-08-14', 'macOS 15.1',    true),
    ('AST-4003', 'E102', 'Security Key', 'YubiKey 5C NFC',              'SN-DSQ-YBK-4003', '2023-08-14', '2028-08-14', 'Firmware 5.7',  true),
    ('AST-4004', 'E103', 'Laptop',       'MacBook Pro 16" M3 Max',      'SN-DSQ-MBP-4004', '2024-02-01', '2027-02-01', 'macOS 15.2',    true),
    ('AST-4005', 'E104', 'Laptop',       'MacBook Air 13" M3',          'SN-DSQ-MBA-4005', '2024-04-20', '2027-04-20', 'macOS 15.1',    true),
    ('AST-4006', 'E105', 'Laptop',       'ThinkPad X1 Carbon Gen 12',   'SN-DSQ-TPD-4006', '2024-05-12', '2027-05-12', 'Ubuntu 24.04',  true),
    ('AST-4007', 'E105', 'Monitor',      'Dell UltraSharp U2723QE 4K',  'SN-DSQ-MON-4007', '2024-05-12', '2027-05-12', 'N/A',           true),
    ('AST-4008', 'E106', 'Laptop',       'MacBook Pro 16" M3 Pro',      'SN-DSQ-MBP-4008', '2023-03-01', '2026-03-01', 'macOS 15.0',    true),
    ('AST-4009', 'E107', 'Laptop',       'ThinkPad P14s Gen 5',         'SN-DSQ-TPD-4009', '2024-06-03', '2027-06-03', 'Ubuntu 24.04',  true),
    ('AST-4010', 'E108', 'Laptop',       'MacBook Air 15" M3',          'SN-DSQ-MBA-4010', '2024-07-15', '2027-07-15', 'macOS 15.2',    true),
    ('AST-4011', 'E109', 'Laptop',       'MacBook Pro 14" M3 Pro',      'SN-DSQ-MBP-4011', '2024-01-08', '2027-01-08', 'macOS 14.7',    false),
    ('AST-4012', 'E110', 'Laptop',       'MacBook Air 13" M2',          'SN-DSQ-MBA-4012', '2023-08-21', '2026-08-21', 'macOS 15.1',    true),
    ('AST-4013', 'E111', 'Laptop',       'ThinkPad X1 Carbon Gen 11',   'SN-DSQ-TPD-4013', '2023-10-09', '2026-10-09', 'Ubuntu 24.04',  true),
    ('AST-4014', 'E112', 'Laptop',       'Dell Latitude 7450',          'SN-DSQ-DEL-4014', '2024-03-04', '2027-03-04', 'Windows 11 Pro',true),
    ('AST-4015', 'E113', 'Laptop',       'MacBook Air 13" M3',          'SN-DSQ-MBA-4015', '2024-09-10', '2027-09-10', 'macOS 15.2',    true),
    ('AST-4016', 'E114', 'Laptop',       'MacBook Pro 14" M3',          'SN-DSQ-MBP-4016', '2024-06-17', '2027-06-17', 'macOS 15.1',    true),
    ('AST-4017', 'E115', 'Laptop',       'ThinkPad X1 Carbon Gen 12',   'SN-DSQ-TPD-4017', '2024-09-02', '2027-09-02', 'Ubuntu 24.04',  true)
ON CONFLICT (asset_tag) DO NOTHING;

-- Baseline Helpdesk Tickets
INSERT INTO hr_it.tickets (
    ticket_id, employee_id, category, priority, subject, description, status, external_provider
) VALUES
    ('DSQ-2026-1001', 'E109', 'IT', 'HIGH',   'MDM compliance patch required on macOS', 'AST-4011 flagged for OS version drift below macOS 15.0 baseline.', 'OPEN',        'local_postgres'),
    ('DSQ-2026-1002', 'E102', 'IT', 'LOW',    'Battery cycle check before refresh',     'Requesting battery health diagnostic ahead of warranty window.',   'IN_PROGRESS', 'local_postgres'),
    ('DSQ-2026-1003', 'E106', 'HR', 'MEDIUM', 'Hybrid desk locker assignment',        'Requesting dedicated locker allocation at Bengaluru office.',       'RESOLVED',    'local_postgres'),
    ('DSQ-2026-1004', 'E111', 'HR', 'LOW',    'FY2026 carry-forward verification',      'Confirming leave carry-forward cap applied from FY2025.',          'CLOSED',      'local_postgres')
ON CONFLICT (ticket_id) DO NOTHING;
