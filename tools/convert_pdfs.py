import os
import sys
import fitz

sys.stdout.reconfigure(encoding='utf-8')

# Folder of PDFs to rasterise; defaults to the NPB figure set.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pdf_folder = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    REPO_ROOT, "results", "figures", "npb"
)

# Get all PDFs in the folder
pdf_files = sorted([f for f in os.listdir(pdf_folder) if f.endswith('.pdf')])

if not pdf_files:
    print("No PDF files found in the folder")
    exit(1)

print(f"Found {len(pdf_files)} PDF files to convert")

# Convert each PDF to PNG
for i, pdf_file in enumerate(pdf_files, 1):
    pdf_path = os.path.join(pdf_folder, pdf_file)
    output_name = pdf_file.replace('.pdf', '.png')
    output_path = os.path.join(pdf_folder, output_name)

    print(f"[{i}/{len(pdf_files)}] Converting {pdf_file}...")

    try:
        # Open the PDF
        doc = fitz.open(pdf_path)

        # Get the first page and render to image
        page = doc[0]
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))  # 2x zoom for better quality
        pix.save(output_path)
        doc.close()

        print(f"  ✓ Saved to {output_name}")
    except Exception as e:
        print(f"  ✗ Error converting {pdf_file}: {e}")

print("\nConversion complete!")
