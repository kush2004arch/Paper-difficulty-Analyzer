from flask import Flask, render_template, request
import os
import re
import sqlite3
from PyPDF2 import PdfReader
from flask import send_file
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.units import inch


# ==========================================
# DIFFICULTY KEYWORDS
# ==========================================

easy_words = {
    "define",
    "list",
    "name",
    "identify",
    "state",
    "mention",
    "recall",
    "what is"
}

medium_words = {
    "explain",
    "describe",
    "compare",
    "differentiate",
    "discuss",
    "write",
    "calculate",
    "solve",
    "illustrate",
    "summarize",
    "apply",
    "demonstrate"
}

hard_words = {
    "analyze",
    "analyse",
    "evaluate",
    "design",
    "justify",
    "create",
    "derive",
    "implement",
    "construct",
    "critique",
    "examine",
    "formulate",
    "develop"
}


# ==========================================
# FLASK APP
# ==========================================

app = Flask(__name__)

UPLOAD_FOLDER = "uploads"

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

GENERATED_FOLDER = "generated_papers"
os.makedirs(GENERATED_FOLDER, exist_ok=True)

# Stores the most recently analyzed questions for PDF generation.
# This keeps the first version simple; later we can move this to a database/session.
latest_analysis = {
    "questions": [],
    "filename": ""
}


# ==========================================
# DATABASE
# ==========================================

DATABASE = "database.db"


def init_database():

    connection = sqlite3.connect(DATABASE)

    cursor = connection.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS analysis_history (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            filename TEXT NOT NULL,

            total_questions INTEGER,

            easy_count INTEGER,

            medium_count INTEGER,

            hard_count INTEGER,

            easy_percentage REAL,

            medium_percentage REAL,

            hard_percentage REAL,

            total_score REAL,

            average_score REAL,

            overall_difficulty TEXT,

            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP

        )
    """)

    connection.commit()

    connection.close()

    print("Database initialized successfully.")


# ==========================================
# QUESTION LENGTH SCORE
# ==========================================

def calculate_length_score(question):

    cleaned_question = re.sub(
        r"Q\d+\.",
        "",
        question
    )

    words = cleaned_question.split()

    word_count = len(words)

    if word_count <= 8:
        return 0

    elif word_count <= 18:
        return 1

    else:
        return 2


# ==========================================
# DIFFICULTY CALCULATION
# ==========================================

def calculate_difficulty(question):

    lower_question = question.lower()

    keyword_score = 0


    # HARD
    for word in hard_words:

        if re.search(
            r"\b" + re.escape(word) + r"\b",
            lower_question
        ):

            keyword_score += 3


    # MEDIUM
    for word in medium_words:

        if re.search(
            r"\b" + re.escape(word) + r"\b",
            lower_question
        ):

            keyword_score += 2


    # EASY
    for word in easy_words:

        if re.search(
            r"\b" + re.escape(word) + r"\b",
            lower_question
        ):

            keyword_score += 1


    length_score = calculate_length_score(question)

    final_score = keyword_score + length_score


    if keyword_score == 0:

        return "Unknown", 0, length_score


    if final_score >= 4:

        difficulty = "Hard"

    elif final_score >= 2:

        difficulty = "Medium"

    else:

        difficulty = "Easy"


    return difficulty, final_score, length_score


# ==========================================
# RECOMMENDATION
# ==========================================

def generate_recommendation(
    easy_percentage,
    medium_percentage,
    hard_percentage,
    overall_difficulty
):

    if hard_percentage >= 60:

        return (
            "This paper is highly difficult. "
            "Consider reducing the number of hard questions "
            "and adding more medium-level questions."
        )

    elif easy_percentage >= 60:

        return (
            "This paper is relatively easy. "
            "Consider adding more medium and hard questions."
        )

    elif (
        easy_percentage >= 20
        and medium_percentage >= 20
        and hard_percentage >= 20
    ):

        return (
            "This paper has a balanced difficulty distribution "
            "across easy, medium, and hard questions."
        )

    elif overall_difficulty == "Hard":

        return (
            "The overall difficulty of this paper is high. "
            "Consider reviewing the distribution of difficult questions."
        )

    elif overall_difficulty == "Easy":

        return (
            "The overall difficulty is low. "
            "Consider including more challenging questions."
        )

    else:

        return (
            "The paper has a moderate difficulty level. "
            "The question distribution can be reviewed for better balance."
        )


# ==========================================
# PAPER SUGGESTION ENGINE
# ==========================================

def generate_paper_suggestion(total_questions, easy_count, medium_count, hard_count):

    # Recommended balanced paper distribution
    recommended_easy = 30
    recommended_medium = 40
    recommended_hard = 30

    # Calculate recommended number of questions
    target_easy = round(total_questions * recommended_easy / 100)
    target_medium = round(total_questions * recommended_medium / 100)
    target_hard = total_questions - target_easy - target_medium

    suggestions = []

    # Easy comparison
    easy_difference = target_easy - easy_count

    if easy_difference > 0:
        suggestions.append(f"Add {easy_difference} more Easy question(s).")
    elif easy_difference < 0:
        suggestions.append(f"Reduce {abs(easy_difference)} Easy question(s).")

    # Medium comparison
    medium_difference = target_medium - medium_count

    if medium_difference > 0:
        suggestions.append(f"Add {medium_difference} more Medium question(s).")
    elif medium_difference < 0:
        suggestions.append(f"Reduce {abs(medium_difference)} Medium question(s).")

    # Hard comparison
    hard_difference = target_hard - hard_count

    if hard_difference > 0:
        suggestions.append(f"Add {hard_difference} more Hard question(s).")
    elif hard_difference < 0:
        suggestions.append(f"Reduce {abs(hard_difference)} Hard question(s).")

    if not suggestions:
        suggestions.append("The current paper already matches the recommended balanced structure.")

    return {
        "easy": target_easy,
        "medium": target_medium,
        "hard": target_hard,
        "easy_percentage": recommended_easy,
        "medium_percentage": recommended_medium,
        "hard_percentage": recommended_hard,
        "suggestions": suggestions
    }



# ==========================================
# RULE-BASED QUESTION GENERATION
# ==========================================

def clean_question(question):
    """Remove an existing question number such as Q1. from the text."""
    return re.sub(r"^\s*Q\d+\.\s*", "", question).strip()


def generate_new_question(question, target_difficulty):
    """
    Create a new question from an existing question using rule-based
    transformations. This is intentionally offline and does not use an API.
    """

    original = clean_question(question)

    # Remove common leading command words so we can build a new question.
    body = re.sub(
        r"^(define|list|name|identify|state|mention|recall|what is|"
        r"explain|describe|compare|differentiate|discuss|write|calculate|"
        r"solve|illustrate|summarize|apply|demonstrate|analyze|analyse|"
        r"evaluate|design|justify|create|derive|implement|construct|"
        r"critique|examine|formulate|develop)\b\s*",
        "",
        original,
        flags=re.IGNORECASE
    ).strip()

    if not body:
        body = original

    # Rule-based templates for each target difficulty.
    if target_difficulty == "Easy":
        generated = f"What is {body}?"
    elif target_difficulty == "Medium":
        generated = f"Explain {body} and describe its important features."
    else:
        generated = (
            f"Analyze {body} and evaluate its practical implications "
            f"with suitable examples."
        )

    return generated


def build_suggested_questions(questions, target_easy, target_medium, target_hard):
    """
    Build a complete suggested paper.

    Existing questions are selected first. If a difficulty category is short,
    questions from the available paper are transformed into the missing
    difficulty using the rule-based generator.
    """

    easy_questions = [q for q in questions if q["difficulty"] == "Easy"]
    medium_questions = [q for q in questions if q["difficulty"] == "Medium"]
    hard_questions = [q for q in questions if q["difficulty"] == "Hard"]

    selected = []

    # Track source questions so we do not transform the same source repeatedly
    # within the same target category.
    used_source_ids = set()

    def add_existing(source_list, amount):
        for item in source_list[:amount]:
            selected.append({
                "question": clean_question(item["question"]),
                "difficulty": item["difficulty"],
                "generated": False
            })

    # Use existing questions first.
    add_existing(easy_questions, target_easy)
    add_existing(medium_questions, target_medium)
    add_existing(hard_questions, target_hard)

    current_easy = min(len(easy_questions), target_easy)
    current_medium = min(len(medium_questions), target_medium)
    current_hard = min(len(hard_questions), target_hard)

    missing = {
        "Easy": target_easy - current_easy,
        "Medium": target_medium - current_medium,
        "Hard": target_hard - current_hard
    }

    # All usable source questions.
    source_questions = [q for q in questions if q["difficulty"] != "Unknown"]

    # Fill missing categories by transforming source questions.
    for target, amount in missing.items():
        if amount <= 0:
            continue

        added = 0

        # Prefer questions that are not already used as existing questions.
        for source_index, source in enumerate(source_questions):
            if added >= amount:
                break

            if source_index in used_source_ids:
                continue

            generated_question = generate_new_question(
                source["question"],
                target
            )

            selected.append({
                "question": generated_question,
                "difficulty": target,
                "generated": True
            })

            used_source_ids.add(source_index)
            added += 1

        # If the paper is very small, allow reuse of source material with a
        # different transformation so the recommended paper can still be filled.
        while added < amount and source_questions:
            source = source_questions[added % len(source_questions)]

            generated_question = generate_new_question(
                source["question"],
                target
            )

            selected.append({
                "question": generated_question,
                "difficulty": target,
                "generated": True
            })

            added += 1

    return selected


# ==========================================
# SUGGESTED PAPER PDF
# ==========================================

def create_suggested_paper_pdf(selected_questions, original_filename):
    """Create a clean PDF from the generated suggested paper."""

    base_name = os.path.splitext(original_filename)[0]
    output_name = f"{base_name}_suggested_paper.pdf"
    output_path = os.path.join(GENERATED_FOLDER, output_name)

    doc = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        rightMargin=50,
        leftMargin=50,
        topMargin=50,
        bottomMargin=50
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "SuggestedTitle",
        parent=styles["Title"],
        alignment=TA_CENTER,
        fontSize=18,
        spaceAfter=12
    )

    subtitle_style = ParagraphStyle(
        "SuggestedSubtitle",
        parent=styles["BodyText"],
        alignment=TA_CENTER,
        fontSize=9,
        spaceAfter=20
    )

    question_style = ParagraphStyle(
        "SuggestedQuestion",
        parent=styles["BodyText"],
        fontSize=11,
        leading=16,
        spaceAfter=12
    )

    story = [
        Paragraph("Suggested Question Paper", title_style),
        Paragraph(
            "Generated using the recommended Easy / Medium / Hard structure.",
            subtitle_style
        )
    ]

    for index, item in enumerate(selected_questions, start=1):
        question_text = (
            item["question"]
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )

        story.append(
            Paragraph(
                f"<b>Q{index}.</b> {question_text}",
                question_style
            )
        )

    doc.build(story)
    return output_path


@app.route("/generate-paper", methods=["POST"])
def generate_paper():

    if not latest_analysis["questions"]:
        return "Please analyze a question paper first."

    questions = latest_analysis["questions"]

    try:
        target_easy = int(request.form.get("easy", 0))
        target_medium = int(request.form.get("medium", 0))
        target_hard = int(request.form.get("hard", 0))
    except (TypeError, ValueError):
        return "Invalid suggested paper structure."

    selected_questions = build_suggested_questions(
        questions,
        target_easy,
        target_medium,
        target_hard
    )

    if not selected_questions:
        return "Unable to generate a suggested paper."

    try:
        pdf_path = create_suggested_paper_pdf(
            selected_questions,
            latest_analysis["filename"]
        )
    except Exception as e:
        return f"PDF generation failed: {e}"

    return send_file(
        pdf_path,
        as_attachment=True,
        download_name=os.path.basename(pdf_path),
        mimetype="application/pdf"
    )


# ==========================================
# HOME
# ==========================================

@app.route("/")
def home():

    return render_template("index.html")


# ==========================================
# ABOUT
# ==========================================

@app.route("/about")
def about():

    return render_template("about.html")


# ==========================================
# RESULT
# ==========================================

@app.route("/result")
def result():

    return render_template("result.html")


# ==========================================
# UPLOAD
# ==========================================

@app.route("/upload", methods=["POST"])
def upload():

    if "paper" not in request.files:

        return "No file part found."


    file = request.files["paper"]


    if file.filename == "":

        return "No file selected."


    if not file.filename.lower().endswith(".pdf"):

        return "Please upload a PDF file."


    # Save PDF

    filepath = os.path.join(
        app.config["UPLOAD_FOLDER"],
        file.filename
    )

    file.save(filepath)


    # Read PDF

    try:

        reader = PdfReader(filepath)

    except Exception as e:

        return f"Unable to read PDF: {e}"


    text = ""


    for page in reader.pages:

        extracted_text = page.extract_text()

        if extracted_text:

            text += extracted_text + "\n"


    # Extract questions

    questions = re.findall(
        r"Q\d+\..*",
        text
    )


    if len(questions) == 0:

        return f"""
        <h2>No Questions Found</h2>

        <h3>Extracted Text:</h3>

        <pre>{text}</pre>
        """


    # ======================================
    # COUNTERS
    # ======================================

    easy_count = 0
    medium_count = 0
    hard_count = 0
    unknown_count = 0

    total_score = 0

    question_results = []


    # ======================================
    # ANALYZE QUESTIONS
    # ======================================

    for question in questions:

        difficulty, score, length_score = calculate_difficulty(
            question
        )

        total_score += score


        if difficulty == "Easy":

            easy_count += 1

        elif difficulty == "Medium":

            medium_count += 1

        elif difficulty == "Hard":

            hard_count += 1

        else:

            unknown_count += 1


        question_results.append({

            "question": question,

            "difficulty": difficulty,

            "score": score,

            "length_score": length_score

        })


    # ======================================
    # CALCULATIONS
    # ======================================

    total_questions = len(questions)


    average_score = (
        total_score / total_questions
    )


    easy_percentage = (
        easy_count / total_questions
    ) * 100


    medium_percentage = (
        medium_count / total_questions
    ) * 100


    hard_percentage = (
        hard_count / total_questions
    ) * 100


    # ======================================
    # OVERALL DIFFICULTY
    # ======================================

    if average_score <= 1.5:

        overall_difficulty = "Easy"

    elif average_score <= 3:

        overall_difficulty = "Medium"

    else:

        overall_difficulty = "Hard"


    # ======================================
    # RECOMMENDATION
    # ======================================

    recommendation = generate_recommendation(

        easy_percentage,

        medium_percentage,

        hard_percentage,

        overall_difficulty

    )

    # Generate a recommended paper structure
    paper_suggestion = generate_paper_suggestion(
        total_questions,
        easy_count,
        medium_count,
        hard_count
    )



    # Store the analyzed questions for the suggested-paper generator.
    latest_analysis["questions"] = question_results
    latest_analysis["filename"] = file.filename

    # ======================================
    # RESULT
    # ======================================

    return render_template(

        "result.html",

        filename=file.filename,

        total_questions=total_questions,

        easy_count=easy_count,

        medium_count=medium_count,

        hard_count=hard_count,

        unknown_count=unknown_count,

        easy_percentage=round(
            easy_percentage,
            2
        ),

        medium_percentage=round(
            medium_percentage,
            2
        ),

        hard_percentage=round(
            hard_percentage,
            2
        ),

        total_score=total_score,

        average_score=round(
            average_score,
            2
        ),

        overall_difficulty=overall_difficulty,

        recommendation=recommendation,

        paper_suggestion=paper_suggestion,

        question_results=question_results

    )


# ==========================================
# START APPLICATION
# ==========================================

if __name__ == "__main__":

    init_database()

    app.run(debug=True)