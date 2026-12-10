using System;
using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace TheAnalyst.API.Data.Migrations
{
    /// <inheritdoc />
    public partial class AddAwsJobLeasesAndArtifactKeys : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.AddColumn<string>(
                name: "ArtifactStorageKey",
                table: "MlModels",
                type: "character varying(500)",
                maxLength: 500,
                nullable: true);

            migrationBuilder.AddColumn<string>(
                name: "ReportPdfStorageKey",
                table: "MlModels",
                type: "character varying(500)",
                maxLength: 500,
                nullable: true);

            migrationBuilder.AddColumn<string>(
                name: "ArtifactStorageKey",
                table: "Experiments",
                type: "character varying(500)",
                maxLength: 500,
                nullable: true);

            migrationBuilder.AddColumn<DateTime>(
                name: "CanceledAt",
                table: "Experiments",
                type: "timestamp with time zone",
                nullable: true);

            migrationBuilder.AddColumn<DateTime>(
                name: "HeartbeatAt",
                table: "Experiments",
                type: "timestamp with time zone",
                nullable: true);

            migrationBuilder.AddColumn<DateTime>(
                name: "LeaseExpiresAt",
                table: "Experiments",
                type: "timestamp with time zone",
                nullable: true);

            migrationBuilder.AddColumn<string>(
                name: "LeaseOwner",
                table: "Experiments",
                type: "character varying(128)",
                maxLength: 128,
                nullable: true);

            migrationBuilder.AddColumn<int>(
                name: "MaxRetries",
                table: "Experiments",
                type: "integer",
                nullable: false,
                defaultValue: 0);

            migrationBuilder.AddColumn<string>(
                name: "PendingDecisionJson",
                table: "Experiments",
                type: "text",
                nullable: true);

            migrationBuilder.AddColumn<string>(
                name: "PendingKind",
                table: "Experiments",
                type: "character varying(30)",
                maxLength: 30,
                nullable: true);

            migrationBuilder.AddColumn<bool>(
                name: "PendingRetryFailed",
                table: "Experiments",
                type: "boolean",
                nullable: false,
                defaultValue: false);

            migrationBuilder.AddColumn<string>(
                name: "ReportPdfStorageKey",
                table: "Experiments",
                type: "character varying(500)",
                maxLength: 500,
                nullable: true);

            migrationBuilder.AddColumn<int>(
                name: "RetryCount",
                table: "Experiments",
                type: "integer",
                nullable: false,
                defaultValue: 0);

            migrationBuilder.CreateIndex(
                name: "IX_Experiments_PendingKind_LeaseExpiresAt",
                table: "Experiments",
                columns: new[] { "PendingKind", "LeaseExpiresAt" });
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropIndex(
                name: "IX_Experiments_PendingKind_LeaseExpiresAt",
                table: "Experiments");

            migrationBuilder.DropColumn(
                name: "ArtifactStorageKey",
                table: "MlModels");

            migrationBuilder.DropColumn(
                name: "ReportPdfStorageKey",
                table: "MlModels");

            migrationBuilder.DropColumn(
                name: "ArtifactStorageKey",
                table: "Experiments");

            migrationBuilder.DropColumn(
                name: "CanceledAt",
                table: "Experiments");

            migrationBuilder.DropColumn(
                name: "HeartbeatAt",
                table: "Experiments");

            migrationBuilder.DropColumn(
                name: "LeaseExpiresAt",
                table: "Experiments");

            migrationBuilder.DropColumn(
                name: "LeaseOwner",
                table: "Experiments");

            migrationBuilder.DropColumn(
                name: "MaxRetries",
                table: "Experiments");

            migrationBuilder.DropColumn(
                name: "PendingDecisionJson",
                table: "Experiments");

            migrationBuilder.DropColumn(
                name: "PendingKind",
                table: "Experiments");

            migrationBuilder.DropColumn(
                name: "PendingRetryFailed",
                table: "Experiments");

            migrationBuilder.DropColumn(
                name: "ReportPdfStorageKey",
                table: "Experiments");

            migrationBuilder.DropColumn(
                name: "RetryCount",
                table: "Experiments");
        }
    }
}
